"""Personal state and queued operation service. No public TCP listener."""

import time, threading, socketserver, secrets, signal, os, json, hashlib, tempfile, contextlib, subprocess
from shelf_episodes import *
from shelf_transfer import BASE
import shelf_cancel as stops
from shelf_jf import Client
from shelf_index import status as inventory_status
from settings import JELLYFIN, MEDIA_MANAGE
from shelf_wait import SourceWatches, Reject
from shelf_activity import Activity


def write(path, data):
    tmp = path.with_suffix(".pending")
    with tmp.open("wb") as f:
        f.write(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode())
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def ts():
    return int(time.time())


def matches_job(job, link, name, sn):
    return hashlib.sha256(link.encode()).hexdigest() == job.get("linkhash") and hashlib.sha256(
        json.dumps((name, sn)).encode()
    ).hexdigest() == job.get("dest")


class State(SourceWatches):
    def __init__(self, folder=PR):
        self.jf = Client()
        self.mutex = threading.RLock()
        self.file = folder / "personal.json"
        self.snapshot = folder / "library.json"
        self.key = (folder / "access.key").read_text().strip()
        if len(self.key) < 30:
            raise ValueError("missing device credential")
        self.current = read(self.file) if self.file.exists() else {"manual": {}, "jobs": {}}
        self.activity = Activity(folder, write)
        self.info = (
            read(self.snapshot)
            if self.snapshot.exists()
            else dict(library={}, films=[], time="", blocked={}, following=[])
        )
        self.previews = {}
        self.idx = catalog()
        self.stamp = 0
        self.ready = threading.Condition(self.mutex)
        self.imports = []
        self.pending = threading.Event()
        self.scanlock = threading.Lock()
        self.restarting = False
        self.manager = None
        self.busy = False
        self.error = "正在连接 Jellyfin" if JELLYFIN else ""
        self.lastAttempt = 0
        for k, j in self.current["jobs"].items():
            self.recover_cancelled(k, j)
            if "parts" in j:
                for p in self.members(j):
                    if p["stage"] == "running":
                        p.update(stage="queued", time=ts())
                self.summarize(j)
            elif j["stage"] == "running":
                j["stage"] = "checking"
                j["time"] = ts()
        self.save()

    def save(self):
        write(self.file, self.current)

    def scan(self):
        with self.scanlock:
            self.lastAttempt = ts()
            try:
                stamp = tuple(
                    p.stat().st_mtime_ns
                    for p in (
                        DATA / "anime_metadata_v4.json",
                        SITE / "catalog.js",
                        DATA / "anime_catalog_enriched.json",
                    )
                )
                idx = catalog() if stamp != self.stamp else self.idx
                if not JELLYFIN:
                    with self.mutex:
                        self.idx = idx
                        self.stamp = stamp
                        self.info = dict(
                            library={},
                            films=[],
                            time="",
                            blocked={k: "未配置 Jellyfin" for k in idx},
                            following=[],
                        )
                    return True
                try:
                    view = self.jf.load(idx)
                except Exception:
                    if self.jf.token:
                        raise
                    view = self.jf.load(idx)
                import shelf_media

                shelf_media.decorate(self.jf, view)
                unavailable = False
                try:
                    rows = tasks()
                except Exception:
                    rows = []
                    unavailable = True
                blocked, following = restrictions(idx, view["library"], rows)
                view.update(blocked=blocked, following=following)
                enrich(idx, view)
                with self.mutex:
                    if self.restarting:
                        return False
                    self.idx = idx
                    self.stamp = stamp
                    self.info = view
                    if getattr(self.jf, "play_index", None):
                        from shelf_player import lib

                        lib.publish(self.jf.play_index, self.pending)
                    self.error = "夸克任务暂不可用" if unavailable else ""
                    if DOWNLOADS:
                        self.reconcile()
                    if DOWNLOADS:
                        self.advance_waits()
                    write(self.snapshot, view)
                    self.save()
                return not unavailable
            except Exception as e:
                with self.mutex:
                    self.error = (
                        str(e) if isinstance(e, Reject) else "Jellyfin 同步失败，保留上次结果"
                    )
                print("scan", type(e).__name__, flush=True)
                return False

    def feed(self):
        while True:
            self.pending.clear()
            self.busy = True
            with self.mutex:
                imports, self.imports = self.imports, []
            for k, v in imports:
                self.notify_library(k, v)
            try:
                self.scan()
            finally:
                self.busy = False
            with self.mutex:
                fast = any(
                    j["stage"] in ("stored", "partial", "checking") and ts() - j["time"] < 180
                    for j in self.current["jobs"].values()
                )
            self.pending.wait(12 if fast else 150)

    def members(self, j):
        return list(j["parts"].values()) if "parts" in j else [j]

    def summarize(self, j):
        if "parts" not in j:
            return
        rows = [p for p in self.members(j) if p["stage"] != "cancelled"]
        states = {p["stage"] for p in rows}
        if not states:
            stage = "cancelled"
        elif "running" in states:
            stage = "running"
        elif "queued" in states:
            stage = "queued"
        elif "checking" in states:
            stage = "checking"
        elif states <= set(("stored", "library", "current", "owned")):
            stage = "library" if states == {"library"} else "stored"
        elif len(states) == 1:
            stage = next(iter(states))
        else:
            stage = (
                "partial"
                if states.intersection(("stored", "current", "owned", "library", "partial"))
                else "failed"
            )
        j.update(stage=stage, time=max([p["time"] for p in rows] or [ts()]))
        if stage not in ("queued", "running"):
            j["ended"] = max([p.get("ended", 0) for p in rows] or [ts()])

    def part_progress(self, k, j, private=False):
        if "final" in j:
            return j["final"]
        if j["stage"] == "queued":
            return {}
        try:
            path = k + (".e%d" % j["ep"] if j.get("single") else "") + ".json"
            v = read(BASE / path)
            if v["run"] != j.get("run"):
                return {}
            if ts() - v["updated"] > 4 or j["stage"] != "running":
                v.update(rate=0, connections=0)
            if private:
                return v
            v["transfers"] = stops.live_transfers(v, j)
            return {
                t: v[t]
                for t in (
                    "started",
                    "updated",
                    "stage",
                    "goal",
                    "active",
                    "failed",
                    "absent",
                    "done",
                    "rate",
                    "connections",
                    "bytes",
                    "total",
                    "switched",
                    "issues",
                    "unpacked",
                    "signatures",
                    "files",
                    "transfers",
                )
                if t in v
            }
        except Exception:
            return {}

    def progress(self, k, j):
        if "parts" not in j:
            return self.part_progress(k, j)
        out = dict(
            goal=[],
            active=[],
            queued=[],
            done=[],
            failed=[],
            absent=[],
            items=[],
            bytes=0,
            total=0,
            rate=0,
            connections=0,
        )
        for p in sorted(self.members(j), key=lambda a: a["order"]):
            stage = p["stage"]
            ep = p["ep"]
            if stage == "cancelled":
                out["items"].append(dict(ep=ep, stage=stage, phase=stage))
                continue
            v = self.part_progress(k, p)
            out.setdefault("transfers", []).extend(v.get("transfers", []))
            out["goal"].append(ep)
            unit = dict(
                ep=ep,
                stage=stage,
                phase=v.get("stage", "probing"),
                switches=v.get("switched", {}).get(str(ep), 0),
                unpacked=ep in v.get("unpacked", []),
                issue=v.get("issues", {}).get(str(ep)),
            )
            unit.update(self.cancellation_state(p))
            for t in ("rate", "connections", "bytes", "total"):
                unit[t] = v.get(t, 0)
                if stage == "running":
                    out[t] += unit[t]
            if stage == "queued":
                out["queued"].append(ep)
            elif stage == "running":
                out["active"].append(ep)
                out.setdefault("stage", unit["phase"])
            elif stage in ("stored", "current", "owned", "library") or ep in v.get("done", []):
                out["done"].append(ep)
            elif stage == "nosource" or v.get("absent"):
                out["absent"].append(ep)
            elif stage != "checking":
                out["failed"].append(ep)
            out["items"].append(unit)
        return out

    def reconcile(self):
        for k, j in list(self.current["jobs"].items()):
            if k not in self.idx or j["stage"] == "cancelled":
                continue
            if "parts" in j:
                seen = {e[0] for e in self.info["library"].get(k, {}).get("episodes", [])}
                for p in self.members(j):
                    if p["stage"] in ("queued", "running", "cancelled"):
                        continue
                    if p["ep"] in seen:
                        p["stage"] = "library"
                    elif p["stage"] == "library":
                        p["stage"] = "unconfirmed"
                self.summarize(j)
            if j["stage"] in ("queued", "running"):
                continue
            x = self.idx[k]
            l = self.info["library"].get(k, {})
            if j["stage"] in ("checking", "owned", "stored", "library", "partial"):
                v = self.progress(k, j)
                goal = set(v.get("goal", []))
                if not x["movie"]:
                    if not l and goal:
                        try:
                            _, _, sn, off, p = layout(x, l)
                            have = sorted(
                                n - off
                                for n in disk(p, sn)
                                if n > off
                                and (not x.get("segment") or n-off<=x["ep"])
                                and (
                                    n - off in (x["auditEpisodes"] if x.get("auditOnly") else x["manualEpisodes"])
                                    if x.get("manualConfirmed") or x.get("auditOnly")
                                    else sn != 0 or n == off + 1
                                )
                            )
                            if have:
                                l = dict(
                                    episodes=[],
                                    count=0,
                                    movie=False,
                                    planned=x.get("ep") or 0,
                                    total=0,
                                    disk=have,
                                    season=sn,
                                    offset=off,
                                )
                                l["missing"] = missing(x, l)
                                self.info["library"][k] = l
                        except Exception:
                            pass
                    have = {row[0] for row in l.get("episodes", [])}
                    if goal and goal <= have:
                        j["stage"] = "library"
                    elif j["stage"] == "library":
                        j["stage"] = "unconfirmed"
                    elif j["stage"] == "checking" and ts() - j["time"] > 600:
                        j["stage"] = "unconfirmed"
                elif l:
                    j["stage"] = "library"
                elif j["stage"] == "checking" and ts() - j["time"] > 600:
                    j["stage"] = "unconfirmed"
            if j["stage"] == "library" and j.get("ended"):
                j.setdefault("indexed", max(0, ts() - j["ended"]))
            if j.get("auto") and ts() >= j.get("next", 0) and not self.error:
                if k in self.info["following"] or (
                    x["st"] == "FINISHED" and not l.get("missing") and l
                ):
                    j["auto"] = False
                    continue
                j["next"] = ts() + 7200
                try:
                    self.enqueue(k, "download", j, automatic=True)
                except Exception:
                    pass

    def prefs(self, req):
        quality = req.get("quality", "auto")
        group = req.get("group", "")
        if (
            quality not in ("auto", "1080", "4k")
            or not isinstance(group, str)
            or not re.fullmatch(r"[\w \u4e00-\u9fff.+&-]{0,32}", group)
            or group.startswith("--")
        ):
            raise Reject("请检查画质或字幕组名称")
        return dict(quality=quality, group=group.strip())

    def cmd(self, k, x, j):
        a = args(k, x) + [
            "--shelf-mode",
            j["mode"],
            "--shelf-quality",
            j["quality"],
            "--shelf-run",
            j["run"],
        ]
        if j["group"]:
            a += ["--shelf-group", j["group"]]
        if j.get("ep"):
            a += ["--shelf-ep", str(j["ep"])]
        if j.get("versionId"):
            a += ["--shelf-version", j["versionId"]]
        return a

    def versions(self, k, ep):
        if (
            not isinstance(k, str)
            or k not in self.idx
            or type(ep) is not int
            or not 1 <= ep <= 3000
        ):
            raise Reject("作品或集号无效")
        preview = self.previews.get(k, {})
        if (
            preview.get("loading")
            or ts() - preview.get("stamp", 0) >= 2700
            or "versions" not in preview
        ):
            raise Reject("片源预览已过期，请重新预览")
        return preview["versions"].get(str(ep), [])

    def movie_checks(self, jobs):
        """Fresh local hints for active previews and past conflicts. Never requeue a job."""
        checks = {}
        stages = ("conflict", "movie_conflict", "unsafe_directory", "owned")
        keys = {k for k, j in jobs.items() if j["stage"] in stages}
        keys.update(k for k, p in self.previews.items() if ts() - p["stamp"] < 2700)
        for k in keys:
            x = self.idx.get(k)
            if not x or not x["movie"] or self.info["library"].get(k) or k in self.info["blocked"]:
                continue
            try:
                link, name, sn, _, _ = layout(x, {})
            except ValueError:
                continue
            # The old generic error also covered a changed share or destination.
            # Classify only the response copy. The original record stays untouched.
            if jobs.get(k, {}).get("stage") == "conflict" and not matches_job(
                self.current["jobs"][k], link, name, sn
            ):
                jobs[k]["stage"] = "source_changed"
            checks[k] = movie_check(MOV / name)
        return checks

    def enqueue(self, k, mode, req, automatic=False, source_retry=False):
        if k not in self.idx:
            raise Reject("该作品没有匹配的资源")
        if self.error or not self.info["time"]:
            raise Reject("请等待同步成功后再下载")
        if k in self.info["blocked"]:
            raise Reject(self.info["blocked"][k])
        x = self.idx[k]
        l = self.info["library"].get(k, {})
        if x.get("segment"):
            if automatic or source_retry or req.get("auto") or req.get("seriesOnly"):
                raise Reject("分篇请单独手动选择下载")
            covered = set(x.get("coverage", []))
            if x.get("infoOnly") or not covered or (mode == "episode" and req.get("ep") not in covered):
                raise Reject("该集暂无已核对片源")
            if mode == "repair" and not covered.intersection(l.get("missing", [])):
                raise Reject("缺集暂无已核对片源")
        if x.get("auditOnly") and (not x.get("auditEpisodes") or
            mode == "episode" and req.get("ep") not in x["auditEpisodes"]):
            raise Reject("该文件没有有效的核对记录，请刷新片源")
        if x.get("auditProof") and (automatic or source_retry or req.get("auto")):
            raise Reject("核对片源仅支持手动下载")
        if (x.get("verifiedExtra") or x.get("manualConfirmed") or x.get("auditOnly")) and (
            automatic or source_retry or req.get("seriesOnly") or req.get("auto")
        ):
            raise Reject("附属作品请单独选择下载")
        ep = req.get("ep", 0) if mode == "episode" else 0
        version = req.get("versionId", "") if not automatic else ""
        if version or "versionId" in req and not automatic:
            if (
                not isinstance(version, str)
                or not re.fullmatch("[a-f0-9]{32}", version)
                or mode != ("download" if x["movie"] else "episode")
                or source_retry
                or req.get("seriesOnly")
                or req.get("auto")
                or not any(
                    r.get("versionId") == version for r in self.versions(k, 1 if x["movie"] else ep)
                )
            ):
                raise Reject("所选版本已变化，请重新预览")
        if x.get("manualConfirmed") and mode == "episode" and ep not in x["manualEpisodes"]:
            raise Reject("该集未手动确认")
        if x["movie"] and (l or mode != "download"):
            raise Reject("已在库中或类型不符")
        if mode == "repair" and not l.get("missing"):
            raise Reject("暂无可确认的缺集")
        if mode == "episode":
            if type(ep) != int or not 1 <= ep <= min(3000, x.get("ep") or 3000):
                raise Reject("集号无效")
            if ep in {e[0] for e in l.get("episodes", [])} | set(l.get("disk", [])):
                raise Reject("本集已在库中")
        if mode == "download" and k in self.info["following"]:
            raise Reject("已在追更，可按缺集补齐")
        if mode == "download" and l and x["st"] == "FINISHED" and not l.get("missing"):
            raise Reject("本季已齐")
        jobs = self.current["jobs"]
        old = jobs.get(k, {})
        busy = old.get("stage") in ("queued", "running")
        if busy and (mode != "episode" or "parts" not in old):
            raise Reject("该作品已有整季或单集任务")
        if mode == "episode" and old.get("parts", {}).get(str(ep), {}).get("stage") in (
            "running",
            "queued",
        ):
            raise Reject("本集已提交，请勿重复下载")
        if not busy and sum(v["stage"] in ("queued", "running") for v in jobs.values()) >= 15:
            raise Reject("队列已有 15 项，请稍后再试")
        link, name, sn, off, path = layout(x, l)
        if sn is None:
            check = movie_check(MOV / name)
            if check["status"] != "ready":
                raise Reject(check["message"])
        if mode == "episode" and ep + off in disk(path, sn):
            raise Reject("本集已写入 NAS，等待 Jellyfin 索引")
        dest = hashlib.sha256(json.dumps((name, sn)).encode()).hexdigest()
        if any(
            q != k and j.get("dest") == dest and j["stage"] in ("queued", "running")
            for q, j in jobs.items()
        ):
            raise Reject("该目录已有相同任务")
        follow = bool(
            (old.get("auto") or mode == "download" and req.get("auto") is True)
            and not x["movie"]
            and x["st"] == "RELEASING"
            and k not in self.info["following"]
        )
        if x.get("segment"):
            follow = False
        if req.get("seriesOnly") is True and (follow or k in self.current.get("waiting", {})):
            raise Reject("该条目已有追更或等待任务")
        meta = dict(
            seriesOnly=req.get("seriesOnly") is True,
            sourceRetry=source_retry,
            stage="queued",
            time=ts(),
            submitted=ts(),
            order=time.time_ns(),
            dest=dest,
            linkhash=hashlib.sha256(link.encode()).hexdigest(),
            run=secrets.token_hex(8),
            ep=ep,
            mode=mode,
            auto=follow,
            next=ts() + 7200,
            **self.prefs(req),
        )
        if version:
            meta["versionId"] = version
            meta["auto"] = False
        if mode == "episode":
            if busy and (old["dest"] != dest or old["linkhash"] != meta["linkhash"]):
                raise Reject("片源或目标目录已变化，请刷新")
            keep = busy or (
                old.get("stage") in ("partial", "stored", "failed", "nosource")
                and ts() - old.get("time", 0) < 1800
            )
            parts = old.get("parts", {}) if keep else {}
            parts[str(ep)] = {**meta, "single": True}
            jobs[k] = {**meta, "parts": parts}
            self.summarize(jobs[k])
        else:
            jobs[k] = meta
        if version:
            waiting = self.current.get("waiting", {}).get(k)
            if waiting:
                waiting["episodes"] = [
                    n for n in waiting["episodes"] if n != (1 if x["movie"] else ep)
                ]
                if not waiting["episodes"]:
                    self.current["waiting"].pop(k, None)
        self.ready.notify_all()

    def do(self, k, job):
        if job.get("cancelling"):
            return "cancelled"
        if self.error or not self.info["time"]:
            if not self.scan():
                return "unavailable"
        elif ts() - self.lastAttempt > 60:
            self.pending.set()
        with self.mutex:
            x = self.idx[k]
            l = self.info["library"].get(k, {})
            if k in self.info["blocked"]:
                return "conflict"
            if x["movie"] and l:
                return "library"
            if job["mode"] == "download" and k in self.info["following"]:
                return "following"
        link, name, sn, _, _ = layout(x, l)
        if not matches_job(job, link, name, sn):
            return "source_changed"
        p = subprocess.run(
            self.cmd(k, x, job),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            errors="replace",
        )
        result = re.findall("^SHELF_RESULT=([a-z_]+)$", p.stdout, re.M)
        if p.returncode == 0 and result:
            return result[-1]
        return "failed"

    def next_job(self):
        # An entire season already has its own two-file pool and takes both slots.
        waiting = []
        occupied = 0
        for k, j in self.current["jobs"].items():
            for p in self.members(j):
                slots = 1 if p.get("single") else 2
                if p["stage"] == "running":
                    occupied += slots
                elif p["stage"] == "queued":
                    waiting.append((p.get("order", p["time"] * 10**9), k, slots, p))
        if not waiting:
            return None
        _, k, slots, p = min(waiting, key=lambda r: r[0])
        if occupied + slots > 2:
            return None
        return k, p

    def notify_library(self, k, v):
        try:
            with self.scanlock:
                x = self.idx[k]
                if x["movie"]:
                    if x.get("verifiedExtra") or x.get("manualConfirmed") or x.get("auditOnly"):
                        _, name, _ = target(x)
                        folder = MOV / name
                        if folder.is_symlink() or folder.resolve().parent != MOV.resolve():
                            return
                        files = [
                            f
                            for f in folder.iterdir()
                            if f.stem == name
                            and VIDEO.search(f.name)
                            and not f.is_symlink()
                            and f.is_file()
                        ]
                        if len(files) == 1:
                            self.jf.refresh_import(x["tid"], None, name, files)
                    return
                _, name, sn, off, path = layout(x, self.info["library"].get(k, {}))
                actual = disk(path, sn)
                files = [
                    actual[n + off]
                    for n in v["done"]
                    if n + off in actual and not actual[n + off].is_symlink()
                ]
                self.jf.refresh_import(x["tid"], sn, name, files)
        except Exception as e:
            print("import refresh", type(e).__name__, flush=True)

    def work(self):
        while True:
            with self.ready:
                task = self.next_job()
                while not task:
                    self.ready.wait()
                    task = self.next_job()
                k, p = task
                p.update(stage="running", dispatch=ts(), time=ts())
                self.summarize(self.current["jobs"][k])
                self.save()
            try:
                status = self.do(k, p)
            except Exception as e:
                print("job", type(e).__name__, flush=True)
                status = "failed"
            with self.ready:
                stopping = p.pop("cancelling", False) or status == "cancelled"
                if stopping and status not in ("stored", "owned", "library", "current"):
                    status = "cancelled"
                p.update(stage=status, time=ts(), ended=ts())
                v = self.part_progress(k, p)
                if status == "cancelled":
                    v.update(stage=status, active=[], failed=[], rate=0, connections=0)
                if p.get("single") or status == "cancelled":
                    p["final"] = v
                if not stopping:
                    self.after_source_job(k, p, v)
                if v.get("started"):
                    p["startup"] = max(0, v["started"] - p.get("submitted", v["started"]))
                self.summarize(self.current["jobs"][k])
                self.save()
                if stopping:
                    with contextlib.suppress(OSError):
                        stops.clear(p["run"])
                self.ready.notify_all()
                if status in ("stored", "partial", "cancelled") and v.get("done"):
                    self.imports.append((k, v))
                self.pending.set()

    def cancellation_state(self, j):
        if j["stage"] not in ("queued", "running") or not j.get("run"):
            return {}
        active = [p for p in self.members(j) if p["stage"] in ("queued", "running")]
        if active and all(p.get("cancelling") for p in active):
            return {"cancelling": True}
        return {"cancelId": j["run"]}

    def stop_retries(self, k, j, part):
        # A pending wait must not immediately submit the episode we just stopped.
        j["auto"] = part["auto"] = False
        waits = self.current.get("waiting", {})
        wait = waits.get(k)
        if not wait:
            return
        if "parts" in j:
            ep = part["ep"]
            wait["episodes"] = [n for n in wait["episodes"] if n != ep]
            wait.get("tried", {}).pop(str(ep), None)
            if not wait["episodes"]:
                waits.pop(k, None)
        elif wait.get("auto"):
            wait.update(paused=True, status="paused")

    def recover_cancelled(self, k, j):
        # Even a restart between the marker write and saving personal.json must
        # never requeue a stopped transfer. Other outstanding episodes can resume.
        for part in self.members(j):
            if part["stage"] not in ("running", "queued"):
                continue
            if not part.pop("cancelling", False) and not stops.requested(part.get("run")):
                continue
            self.stop_retries(k, j, part)
            part.update(stage="cancelled", time=ts(), ended=ts())

    def cancel(self, k, req):
        j = self.current["jobs"].get(k)
        if not j:
            raise Reject("未找到下载任务，请刷新")
        target = j
        if "ep" in req:
            ep = req["ep"]
            if type(ep) is not int or str(ep) not in j.get("parts", {}):
                raise Reject("分集任务已更新，请刷新")
            target = j["parts"][str(ep)]
        # Older pages could only withdraw one queued item. Never let a stale
        # click stop a replacement download or an expanded episode group.
        legacy = "cancelId" not in req and "parts" not in target and target["stage"] == "queued"
        if not legacy and (not target.get("run") or req.get("cancelId") != target["run"]):
            raise Reject("下载任务已更新，请刷新后重新选择")
        active = [p for p in self.members(target) if p["stage"] in ("queued", "running")]
        if not active:
            raise Reject("任务已结束，已入库的文件会保留")
        for part in active:
            if part.get("cancelling"):
                continue
            if part["stage"] == "running":
                try:
                    stops.request(part["run"])
                except (OSError, ValueError, KeyError):
                    raise Reject("暂时无法停止传输，请刷新后重试") from None
                # Keep this slot occupied until the worker has exited.
                part["cancelling"] = True
            else:
                part.update(stage="cancelled", time=ts(), ended=ts())
            self.stop_retries(k, j, part)
        self.summarize(j)
        self.ready.notify_all()

    def action(self, req):
        if (
            not isinstance(req, dict)
            or not isinstance(req.get("key"), str)
            or not secrets.compare_digest(req["key"].encode(), self.key.encode())
        ):
            return 401, {"error": "请先连接个人片库"}
        act = req.get("action")
        if self.restarting:
            raise Reject("设置正在应用")
        if act in ("versions", "speedStatus"):
            import shelf_probe

            with self.mutex:
                return 200, shelf_probe.action(self, req)
        if act in (
            "mediaPreview",
            "mediaTrash",
            "mediaList",
            "mediaRestore",
            "mediaPurgePreview",
            "mediaPurge",
        ):
            import shelf_media

            return 200, shelf_media.action(self, req)
        if act in ("manualReview", "manualConfirm", "manualList", "manualUndo"):
            import shelf_manual

            return 200, shelf_manual.action(self, req)
        if act == "playbackChanged":
            if ts() - self.lastAttempt > 4:
                self.pending.set()
            return 200, {"ok": True}
        mgr = self.manager
        if mgr and act in ("catalogHistory", "catalogRefresh", "catalogRollback"):
            if act == "catalogHistory":
                import kdocs_sync

                return 200, kdocs_sync.history(req, mgr.config["kdocs"])
            if act == "catalogRollback":
                if req.get("confirm") is not True:
                    raise Reject("请确认回滚")
                return 200, mgr.jobs.launch("kdocs", kind="rollback", target=req.get("run"))
            return 200, mgr.jobs.launch("kdocs")
        qauth = None
        if mgr and mgr.linked():
            if act in ("quarkOpen", "quarkPoll"):
                return 200, mgr.quark.poll(start=act == "quarkOpen")
            qauth = mgr.quark.status(force=act == "sync")
            if qauth["incident"] and act in (
                "preview",
                "episode",
                "repair",
                "download",
                "speedTest",
                "switchVersion",
            ):
                return 409, dict(error="夸克登录已过期，请扫码恢复", quark=qauth)
        if act == "picks" and mgr:
            return 200, mgr.jobs.picks()
        if act not in ("sync", "activity", "watch", "status") and not DOWNLOADS:
            raise Reject("本机未启用下载")
        with self.mutex:
            if self.restarting:
                raise Reject("设置正在应用")
            if act in ("speedTest", "switchVersion"):
                import shelf_probe

                return 200, shelf_probe.action(self, req)
            if act == "activity":
                return 200, self.activity.handle(req, self.idx)
            if act == "sync":
                if not self.busy and ts() - self.lastAttempt > 10:
                    self.pending.set()
            elif act in (
                "sourceAdd",
                "sourceDrop",
                "waitStart",
                "waitPause",
                "waitResume",
                "waitStop",
                "waitAuto",
            ):
                k = req.get("id")
                if not isinstance(k, str) or k not in self.idx:
                    raise Reject("未找到该作品")
                self.change_source(k, act, req)
                self.save()
            elif act in ("watch", "download", "repair", "episode", "cancel", "preview", "unfollow"):
                k = req.get("id")
                if not isinstance(k, str) or (k not in self.idx and k not in self.info["library"]):
                    raise Reject("未找到该作品")
                if act == "watch":
                    if type(req.get("value")) != bool:
                        raise Reject("无效标记")
                    if req["value"]:
                        self.current["manual"][k] = ts()
                    else:
                        self.current["manual"].pop(k, None)
                elif act == "unfollow":
                    if k in self.current["jobs"]:
                        self.current["jobs"][k]["auto"] = False
                elif act == "preview":
                    if k not in self.idx or k in self.info["blocked"]:
                        raise Reject("资源尚未确认")
                    self.preview(k, req)
                elif act != "cancel":
                    self.enqueue(k, act, req)
                else:
                    self.cancel(k, req)
                self.save()
            elif act != "status":
                raise Reject("不支持此操作")
            jobs = {}
            for k, j in self.current["jobs"].items():
                jobs[k] = {
                    t: j[t]
                    for t in (
                        "stage",
                        "after",
                        "time",
                        "mode",
                        "ep",
                        "auto",
                        "next",
                        "startup",
                        "indexed",
                    )
                    if t in j
                }
                jobs[k].update(self.cancellation_state(j))
                if re.fullmatch(r"[0-9]{1,9}", k):
                    jobs[k]["progress"] = {
                        a: v for a, v in self.progress(k, j).items() if a != "signatures"
                    }
            try:
                cron = read(BASE / "cron.json")
                if ts() - cron.get("updated", 0) > 5:
                    cron = {}
            except Exception:
                cron = {}
            lib = {
                k: {t: v for t, v in l.items() if t != "folder"}
                for k, l in self.info["library"].items()
            }
            return 200, {
                **self.info,
                "quark": qauth,
                "jellyfin": bool(JELLYFIN),
                "downloads": DOWNLOADS,
                "mediaManage": MEDIA_MANAGE and bool(JELLYFIN),
                "inventory": inventory_status(),
                "library": lib,
                "manual": self.current["manual"].copy(),
                "jobs": jobs,
                "movieChecks": self.movie_checks(jobs),
                "cron": cron,
                "backups": self.source_rows(),
                "waiting": self.waiting_rows(),
                "preview": {
                    k: {a: b for a, b in v.items() if a not in ("signatures", "versions")}
                    for k, v in self.previews.items()
                    if ts() - v["stamp"] < 2700
                },
                "error": self.error,
                "busy": self.busy or self.pending.is_set(),
                "now": ts(),
            }

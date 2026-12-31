"""Private per-work links and durable, per-episode source watches."""

import re, time, threading, subprocess, secrets, json
from shelf_links import canonical, ident, ref


class Reject(Exception):
    pass


def now():
    return int(time.time())


INTERVAL = 7200


class SourceWatches:
    def source_rows(self):
        return {
            k: [ref(link) for link in rows]
            for k, rows in self.current.get("extraSources", {}).items()
            if rows
        }

    def waiting_rows(self):
        return {
            k: {
                a: v
                for a, v in w.items()
                if a in ("episodes", "paused", "last", "next", "status", "auto")
            }
            for k, w in self.current.get("waiting", {}).items()
        }

    def change_source(self, k, act, req):
        if k not in self.idx:
            raise Reject("未找到对应的作品")
        x = self.idx[k]
        if x.get("manualConfirmed") or x.get("auditOnly") or (x.get("segment") and act in ("sourceAdd","waitStart","waitResume","waitAuto")):
            raise Reject("核对作品仅使用已确认的文件")
        if (x.get("verifiedExtra") or x.get("auditProof") and act.startswith("wait")) and act in ("sourceAdd", "waitStart", "waitResume", "waitAuto"):
            raise Reject("附属作品仅使用已核对的单片片源")
        if act in ("sourceAdd", "sourceDrop"):
            self.prefs(req)
            if self.current["jobs"].get(k, {}).get("stage") in ("queued", "running"):
                raise Reject("请在本次任务结束后调整片源")
            rows = list(self.current.get("extraSources", {}).get(k, []))
            if act == "sourceAdd":
                if k in self.info["blocked"]:
                    raise Reject("作品或季号暂未确认")
                try:
                    url = canonical(req.get("url"))
                except ValueError as exc:
                    raise Reject(str(exc))
                if any(
                    ident(url) == ident(link)
                    for link in rows + [v["quark"] for v in x["candidates"]]
                ):
                    raise Reject("该分享已在片源列表中")
                if len(rows) >= 6:
                    raise Reject("每部最多添加 6 条备用分享")
                rows.append(url)
            else:
                new = [url for url in rows if ref(url) != req.get("ref")]
                if new == rows:
                    raise Reject("该备用源已移除")
                rows = new
            data = self.current.setdefault("extraSources", {})
            if rows:
                data[k] = rows
            else:
                data.pop(k, None)
            self.previews.pop(k, None)
            self.save()
            try:
                self.preview(k, req)
            except Reject:
                pass
            return
        wait = self.current.setdefault("waiting", {})
        w = wait.get(k)
        if act == "waitStart":
            if k in self.info["blocked"] or self.error:
                raise Reject("请在片库同步完成后再试")
            if w:
                raise Reject("已在等待列表中")
            p = self.previews.get(k, {})
            if not p or "available" not in p or now() - p["stamp"] >= 2700:
                raise Reject("请先预览当前片源")
            l = self.info["library"].get(k, {})
            end = (1 if x["movie"] else min(x.get("ep") or 0, 3000)) if x["st"] == "FINISHED" else 0
            requested = (
                ([1] if not l else [])
                if x["movie"]
                else l.get("missing") or (range(1, end + 1) if not l else [])
            )
            eps = set(requested) - set(p["available"])
            if not eps:
                raise Reject("当前没有缺源的已播集数")
            self.arm(k, eps, {}, self.prefs(req), auto=req.get("auto") is True)
            return
        if not w:
            raise Reject("等待记录已更新，请刷新")
        if act == "waitStop":
            wait.pop(k)
        else:
            if act == "waitPause":
                w.update(paused=True, status="paused")
            elif act == "waitResume":
                w.update(paused=False, status="waiting", next=now() + 1)
            elif act == "waitAuto":
                if type(req.get("auto")) != bool:
                    raise Reject("无效的等待设置")
                w["auto"] = req["auto"]
                if w["auto"] and not w.get("paused"):
                    w.update(next=now() + 1, status="waiting")
            else:
                raise Reject("未知操作")
        if act in ("waitPause", "waitStop") or act == "waitAuto" and not w.get("auto"):
            j = self.current["jobs"].get(k)
            if j:
                for part in self.members(j):
                    if part.get("sourceRetry") and part["stage"] == "queued":
                        part.update(stage="cancelled", time=now())
                self.summarize(j)
        self.pending.set()

    def arm(self, k, eps, tried, pref, auto=True):
        if not eps or (self.idx.get(k, {}).get("manualConfirmed") or self.idx.get(k, {}).get("auditOnly") or self.idx.get(k, {}).get("segment") or self.idx.get(k, {}).get("auditProof")):
            return
        waits = self.current.setdefault("waiting", {})
        w = waits.setdefault(
            k, dict(episodes=[], tried={}, auto=auto, paused=False, **self.prefs(pref))
        )
        w["episodes"] = sorted(set(w["episodes"]) | set(eps))
        w["tried"].update({str(n): tried[str(n)] for n in eps if str(n) in tried})
        w["next"] = now() + INTERVAL
        if not w["paused"]:
            w["status"] = "need_new" if w["tried"] else "waiting"

    def after_source_job(self, k, j, v):
        x = self.idx.get(k, {})
        if (
            j.get("versionId")
            or j.get("seriesOnly")
            or x.get("verifiedExtra")
            or x.get("auditOnly") or x.get("segment") or x.get("auditProof") or x.get("manualConfirmed")
        ):
            return
        w = self.current.get("waiting", {}).get(k)
        if j.get("sourceRetry") and not w:
            return
        bad = set(v.get("absent", []))
        failed = set(v.get("failed", []))
        if failed:
            self.current["jobs"][k]["auto"] = False
            if w:
                w["episodes"] = sorted(set(w["episodes"]) - failed)
                if not w["episodes"]:
                    self.current["waiting"].pop(k, None)
        if bad and j["stage"] in ("partial", "failed", "nosource", "expired", "unavailable"):
            self.arm(k, bad, v.get("signatures", {}), j)
        if w and v.get("done"):
            w["episodes"] = sorted(set(w["episodes"]) - set(v["done"]))
            if not w["episodes"]:
                self.current["waiting"].pop(k, None)

    def advance_waits(self):
        if self.error:
            return
        waits = self.current.get("waiting", {})
        for k, w in sorted(list(waits.items()), key=lambda item: item[1]["next"]):
            if (
                k not in self.idx
                or self.idx[k].get("verifiedExtra")
                or (self.idx[k].get("manualConfirmed") or self.idx[k].get("auditOnly") or self.idx[k].get("segment") or self.idx[k].get("auditProof"))
            ):
                continue
            l = self.info["library"].get(k, {})
            have = {e[0] for e in l.get("episodes", [])} | set(l.get("disk", []))
            if l and self.idx[k]["movie"]:
                have.add(1)
            w["episodes"] = sorted(set(w["episodes"]) - have)
            if not w["episodes"]:
                waits.pop(k, None)
                continue
            w["tried"] = {a: b for a, b in w["tried"].items() if int(a) in w["episodes"]}
            if w["paused"] or w["next"] > now():
                continue
            if k in self.info["blocked"] or k in self.info["following"] or l.get("mixed"):
                w.update(status="blocked", next=now() + INTERVAL)
                continue
            if self.current["jobs"].get(k, {}).get("stage") in ("running", "queued"):
                continue
            if self.previews.get(k, {}).get("loading"):
                continue
            try:
                self.preview(k, w, monitor=w)
            except Reject:
                break
            w.update(next=now() + INTERVAL, status="checking")

    def checked(self, k, w, p):
        if (self.idx.get(k, {}).get("manualConfirmed") or self.idx.get(k, {}).get("auditOnly") or self.idx.get(k, {}).get("segment") or self.idx.get(k, {}).get("auditProof")):
            return
        if self.current.get("waiting", {}).get(k) is not w or w["paused"]:
            return
        w.update(last=now(), next=now() + INTERVAL)
        if "available" not in p or p.get("sourceState") == "unavailable":
            w["status"] = "unavailable"
            return
        if p.get("sourceState") == "expired":
            w["status"] = "expired"
            return
        ready = sorted(
            n
            for n in w["episodes"]
            if n in p["available"] and p["signatures"].get(str(n)) != w["tried"].get(str(n))
        )
        w["status"] = "ready" if ready else "need_new" if w["tried"] else "waiting"
        if not ready or not w["auto"]:
            return
        if (
            self.error
            or k not in self.idx
            or k in self.info["blocked"]
            or k in self.info["following"]
        ):
            w["status"] = "blocked"
            return
        if self.current["jobs"].get(k, {}).get("stage") in ("queued", "running"):
            return
        for n in ready[:24]:
            try:
                self.enqueue(
                    k,
                    "download" if self.idx[k]["movie"] else "episode",
                    dict(**self.prefs(w), ep=n),
                    source_retry=True,
                )
            except (Reject, ValueError, OSError):
                continue
            w["status"] = "queued"

    def preview(self, k, req, monitor=None):
        pref = self.prefs(req)
        if self.previews.get(k, {}).get("loading"):
            return
        if sum(bool(v.get("loading")) for v in self.previews.values()) >= 2:
            raise Reject("正在查其他资源，请稍候")
        self.previews = {
            q: v for q, v in self.previews.items() if v.get("loading") or now() - v["stamp"] < 2700
        }
        if len(self.previews) >= 24:
            self.previews.pop(next(q for q, v in self.previews.items() if not v.get("loading")))
        placeholder = dict(stamp=now(), loading=True)
        self.previews[k] = placeholder

        def load():
            try:
                p = subprocess.run(
                    self.cmd(
                        k, self.idx[k], dict(**pref, mode="preview", run=secrets.token_hex(8))
                    ),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    timeout=495,
                )
                v = json.loads(re.findall(r"^SHELF_PREVIEW=(.+)$", p.stdout, re.M)[-1])
            except Exception:
                v = dict(stamp=now(), error="暂未核对到匹配的版本，请稍后重试")
            with self.mutex:
                if self.previews.get(k) is not placeholder:
                    return
                self.previews[k] = {**v, **pref}
                if monitor is not None:
                    try:
                        self.checked(k, monitor, v)
                    except Exception:
                        monitor["status"] = "unavailable"
                    self.save()

        threading.Thread(target=load, daemon=True).start()

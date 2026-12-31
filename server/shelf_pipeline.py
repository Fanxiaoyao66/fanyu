"""Episode-specific transfer from a catalog ID. No API accepts a remote file path."""

from shelf_source import *
import shelf_transfer as tr
import shelf_titles as titles
import fcntl, shutil, threading, tempfile, contextlib


class Meter:
    def __init__(self, k, run):
        self.path = BASE / (k + ".json")
        self.mutex = threading.RLock()
        self.parts = {}
        self.last = 0
        self.v = dict(
            run=run, stage="probing", goal=[], done=[], failed=[], absent=[], active=[], total=0
        )
        self.out()

    def out(self, stage="", **more):
        with self.mutex:
            self.v.update(more)
            if stage:
                self.v["stage"] = stage
            if stage == "downloading":
                self.v.setdefault("started", int(time.time()))
            self.last = time.monotonic()
            b = r = n = 0
            active = []
            for ep, (size, rate, con, t) in self.parts.items():
                b += size
                if ep not in self.v["done"] + self.v["failed"]:
                    active.append(ep)
                    if self.last - t < 4:
                        r += rate
                        n += con
            self.v.update(updated=int(time.time()), bytes=b, rate=r, connections=n, active=active)
            tr.atomic(self.path, self.v, True)

    def tick(self, ep):
        def cb(b, t, r, n):
            with self.mutex:
                self.parts[ep] = (b, r, n, time.monotonic())
                if time.monotonic() - self.last > 0.42 or b == t:
                    self.out(
                        "verifying"
                        if b == t and not any(v[1] for v in self.parts.values())
                        else "downloading"
                    )

        return cb

    def finish(self, ep, ok):
        with self.mutex:
            self.v["done" if ok else "failed"].append(ep)
            self.out()


def make(path):
    if not path.exists():
        path.mkdir()
        path.chmod(0o755)
    if path.is_symlink() or not path.is_dir():
        raise ValueError("directory")


def run_7z(cmd, password, output, limit, timeout):
    import resource

    with subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=output, stderr=subprocess.DEVNULL
    ) as proc:
        try:
            resource.prlimit(proc.pid, resource.RLIMIT_FSIZE, (limit, limit))
            proc.communicate((password + "\n").encode(), timeout=timeout)
        except Exception:
            proc.kill()
            raise
    return proc.returncode == 0


def manual_member(listing):
    """Without trustworthy episode numbers only a single, unambiguous video is eligible."""
    if len(listing) > 2 * 1024**2:
        raise ValueError("archive listing")
    blocks = listing.decode("utf-8").replace("\r\n", "\n").strip("\n").split("\n\n")
    if len(blocks) > 512:
        raise ValueError("archive listing")
    video = None
    seen = set()
    for block in blocks:
        row = {}
        for line in block.splitlines():
            key, sep, value = line.partition(" = ")
            if not sep or key in row:
                raise ValueError("archive listing")
            row[key] = value
        name = row.get("Path", "")
        attrs = row.get("Attributes", "")
        parts = re.split(r"[/\\]", name.rstrip("/\\"))
        canonical = "/".join(parts).casefold()
        if (
            not name
            or len(name) > 1024
            or canonical in seen
            or name.startswith(("@", "-"))
            or any(p in ("", ".", "..") for p in parts)
            or re.search(r"[:*?\x00-\x1f\x7f]", name)
            or row.get("Symbolic Link")
            or row.get("Hard Link")
            or row.get("Alternate Stream") == "+"
            or re.search(r"(?:^|\s)[bclps][rwxStTs-]{9}", attrs)
        ):
            raise ValueError("archive path")
        seen.add(canonical)
        if (
            row.get("Folder") == "+"
            or attrs.startswith("D")
            or re.search(r"(?:^|\s)d[rwxStTs-]{9}", attrs)
        ):
            continue
        if re.search(r"\.(?:ass|srt|ssa|vtt|txt|nfo|jpg|jpeg|png|ttf|otf)\Z", name, re.I):
            continue
        if video is not None or not re.search(r"\.(?:mkv|mp4|avi|mov|m4v|ts)\Z", name, re.I):
            raise ValueError("archive contents")
        video = row
    if not video:
        raise ValueError("archive contents")
    return video


def extract(arc, out, v, pws, manual=False):
    # Never execute self-extracting files or trust internal filenames as output paths.
    for pw in [""] + [
        s for s in pws[:6] if isinstance(s, str) and s and len(s) < 120 and "\n" not in s
    ]:
        cmd = ["7z", "l", "-slt", "-ba", str(arc)]
        if manual:
            # A malicious archive may have an enormous directory even when its file is small.
            with tempfile.TemporaryFile(dir=arc.parent) as listing:
                if not run_7z(cmd, pw, listing, 2 * 1024**2, 45):
                    continue
                listing.seek(0)
                item = manual_member(listing.read(2 * 1024**2 + 1))
        else:
            r = subprocess.run(cmd, input=(pw + "\n").encode(), capture_output=True, timeout=45)
            if r.returncode:
                continue
            items = []
            for block in r.stdout.decode(errors="replace").strip().split("\n\n"):
                row = dict(s.split(" = ", 1) for s in block.splitlines() if " = " in s)
                nm = row.get("Path", "")
                safe = not (
                    nm.startswith(("@", "-", "/", "\\"))
                    or ".." in re.split(r"[/\\]", nm)
                    or ":" in nm
                    or row.get("Symbolic Link")
                    or row.get("Hard Link")
                )
                if (
                    safe
                    and VIDEO.search(nm)
                    and epnum(Path(nm).name) == v["number"]
                    and not EXTRA.search(nm)
                    and not (season_hints(nm) - {v["season"]})
                ):
                    items.append(row)
            if len(items) != 1:
                raise ValueError("archive numbering")
            item = items[0]
        size = int(item["Size"])
        nm = item["Path"]
        if not 0 < size < min(
            shutil.disk_usage(out.parent).free - 536870912, 4 * v["size"] + 104857600
        ) or nm.startswith(("@", "-")):
            raise ValueError("archive member")
        opts = ["7z", "x", "-so", "-spd", "-y", str(arc), "--", nm]
        with out.open("xb") as f:
            ok = run_7z(opts, pw, f, size, 450)
            f.flush()
            os.fsync(f.fileno())
        if ok and tr.valid(out, size, video=True):
            return Path(nm).suffix.lower()
        out.unlink(missing_ok=True)
    raise ValueError("archive")


def addsub(sub, path):
    ext = sub.get("ext", "")
    if ext not in ("ass", "srt", "ssa", "sub", "vtt") or not sub.get("url", "").startswith(
        "https://"
    ):
        return False
    dest = path.with_suffix(".zh." + ext)
    if dest.exists() or dest.is_symlink():
        return False
    import urllib.request

    req = urllib.request.Request(
        sub["url"],
        headers={
            "Cookie": sub.get("cookie", ""),
            "User-Agent": "Mozilla/5.0",
            "Referer": "https://pan.quark.cn/",
        },
    )
    with urllib.request.urlopen(req, timeout=35) as r:
        data = r.read(16 * 1024**2)
        if (
            r.status != 200
            or not data
            or len(data) >= 16 * 1024**2
            or b"<html" in data[:1000].lower()
        ):
            return False
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, suffix=".part") as f:
        f.write(data)
    tmp = Path(f.name)
    try:
        tmp.chmod(0o644)
        tr.publish(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    return True


def mark_candidates(m, pool, report, goal):
    sigs = {
        str(n): ref("|".join(sorted(fingerprint(v) for v in pool[n]))) for n in goal if n in pool
    }
    absent = sorted(set(goal) - set(pool))
    state = (
        "expired"
        if report and all(r["status"] == "expired" for r in report)
        else "unavailable"
        if not pool and any(r["status"] == "unavailable" for r in report)
        else "nosource"
    )
    total = sum(pool[n][0]["size"] for n in goal if n in pool)
    m.out(
        "saving",
        total=total,
        goal=goal,
        absent=absent,
        signatures=sigs,
        switched={},
        issues={},
        unpacked=[],
        files={},
    )
    return state, absent, total


def adjust(m, n, v, old=None, attempt=0):
    with m.mutex:
        if old:
            m.parts.pop(n, None)
            m.v["total"] += v["size"] - old["size"]
            m.v["switched"][str(n)] = attempt
        m.v["files"][str(n)] = "archive" if v["kind"] == "archive" else "video"
        m.out("switching" if old else "saving")


def pick_files(batch):
    first = batch[0]
    spec = dict(
        link=first["link"],
        folder=first["folder"],
        files=[[v[a] for a in ("fid", "name", "size")] for v in batch],
    )
    return qapi("shelf-pick", body=spec)


def account_url(fid):
    row = qapi("urls", fid, timeout=55)
    return row["urls"][fid], row["cookie"] + "; " + (row.get("dlcookies", {}).get(fid) or "")


def movie_conflict(folder):
    return (
        folder.is_symlink()
        or folder.resolve().parent != MOV.resolve()
        or folder.exists()
        and (not folder.is_dir() or any(not p.name.startswith(".fanyu-") for p in folder.iterdir()))
    )


def transfer(ctl, x, l, mode, specific, pref, m):
    _, name, sn, off, path = layout(x, l)
    movie = sn is None
    if movie:
        # Explicit film picks use the same private staging, validation and extraction as episodes.
        if not x.get("manualConfirmed") or mode != "download":
            return "denied"
        if l or on_disk(name, None):
            return "owned"
        path = MOV / name
        if movie_conflict(path):
            return "conflict"
    pool, report = pool_for(x, **pref)
    goal = [1] if movie else wanted(x, l, pool, mode, specific)
    state, absent, total = mark_candidates(m, pool, report, goal)
    todo = [n for n in goal if n in pool]
    if not goal:
        return "current" if pool or mode == "repair" else state
    if not todo:
        return state
    if shutil.disk_usage(MOV if movie else TV).free < total + 2 * 1024**3:
        return "space"
    with source_lock("folder:" + str(path.parent)):
        make(path.parent)
        make(path)
    local = []
    try:
        value = read(PR / "arc_passwords.json").get(name, [])
        local = value if isinstance(value, list) else [value]
    except Exception:
        pass
    passwords = {}
    pwlock = threading.Lock()

    def get_pws(v):
        url = v["link"]
        with pwlock:
            if url not in passwords:
                values = list(v["passwords"]) + local
                if not values:
                    with contextlib.suppress(Exception):
                        values = qapi("probe", url, timeout=90).get("passwords", [])
                passwords[url] = values
            return passwords[url]

    def current(n, v):
        ensure_allowed(name, sn, public_part(v["link"]))
        if path.is_symlink() or path.parent.is_symlink():
            raise ValueError("path")
        return not movie_conflict(path) if movie else n + off not in disk(path, sn)

    def worker(n, v, saved):
        fid = str(saved["fid"])
        arc = v["kind"] == "archive"

        def resolve():
            return account_url(fid)

        stem = name if movie else "%s - S%02dE%02d" % (name, sn, n + off)
        stage = path / (
            ".fanyu-" + hashlib.sha256((fid + stem).encode()).hexdigest()[:24] + ".stage"
        )
        if not current(n, v):
            return None
        if stage.is_symlink():
            raise ValueError("path")
        if stage.exists() and not tr.valid(stage, v["size"], saved.get("md5"), not arc):
            raise ValueError("stage")
        if not stage.exists():
            tr.fetch(
                resolve,
                stage,
                v["size"],
                fid,
                ctl.UA_DL,
                kind="archive" if arc else "movie" if movie else "episode",
                md5=saved.get("md5"),
                video=not arc,
                slots=16,
                cb=m.tick(n),
                check=lambda: current(n, v),
            )
        src = stage
        ext = Path(v["name"]).suffix.lower()
        if arc:
            m.out("extracting")
            src = stage.with_suffix(".unpack")
            if src.is_symlink() or src.exists():
                raise ValueError("path")
            try:
                ext = extract(stage, src, v, get_pws(v), manual=x.get("manualConfirmed") is True)
            except Exception as exc:
                src.unlink(missing_ok=True)
                # A rejected, fully downloaded package is not a resumable video.
                if stage.is_file() and not stage.is_symlink():
                    stage.unlink()
                raise ValueError("archive") from exc
        try:
            try:
                title = title_task.result(timeout=6).get(n, "")
            except Exception:
                title = ""
            dest = path / titles.filename(stem, title, ext)
            with (PR / "quark_sync.lock").open("a") as f:
                fcntl.flock(f, fcntl.LOCK_EX)
                if not current(n, v):
                    return None
                src.chmod(0o644)
                tr.publish(src, dest)
            if arc:
                with m.mutex:
                    m.v["unpacked"].append(n)
            return dest
        finally:
            if arc:
                src.unlink(missing_ok=True)
            if not current(n, v):
                stage.unlink(missing_ok=True)

    def save_batch(batch):
        first = batch[0]
        ensure_allowed(name, sn, public_part(first["link"]))
        try:
            return pick_files(batch)
        except Exception:
            return {}

    published = {}

    def work(n, first_saved, retry_single):
        old = None
        ok = False
        issue = "transfer"
        try:
            for attempt, v in enumerate(pool[n]):
                if not current(n, v):
                    ok = True
                    break
                adjust(m, n, v, old, attempt)
                try:
                    saved = first_saved if attempt == 0 else None
                    if not saved and (attempt or retry_single):
                        saved = save_batch([v]).get(str(v["fid"]))
                    if not saved or saved.get("size") != v["size"]:
                        raise ValueError("save")
                    dst = worker(n, v, saved)
                    if dst:
                        with m.mutex:
                            published[n] = (dst, v)
                    ok = bool(dst) or not current(n, v)
                    if ok:
                        break
                except Exception as exc:
                    issue = (
                        "archive"
                        if str(exc) == "archive"
                        else "save"
                        if str(exc) == "save"
                        else "transfer"
                    )
                    tr.metric(
                        dict(
                            kind="candidate",
                            ep=n,
                            attempt=attempt + 1,
                            error=type(exc).__name__,
                            ok=False,
                        )
                    )
                    if (
                        isinstance(exc, (PermissionError, FileExistsError))
                        or str(exc) in ("path", "space", "cancelled")
                        or getattr(exc, "errno", 0) == 28
                    ):
                        break
                old = v
        finally:
            if not ok:
                with m.mutex:
                    m.v["issues"][str(n)] = issue
            m.finish(n, ok)

    batches = collections.defaultdict(list)
    for n in todo:
        v = pool[n][0]
        batches[v["link"], v["folder"]].append(n)
    with cf.ThreadPoolExecutor(max_workers=2) as ex:
        title_task = ex.submit(titles.names, x, tuple(todo))
        tasks = []
        for nums in batches.values():
            for i in range(0, len(nums), 10):
                chunk = [n for n in nums[i : i + 10] if current(n, pool[n][0])]
                for n in nums[i : i + 10]:
                    if n not in chunk:
                        m.finish(n, True)
                if not chunk:
                    continue
                saved = save_batch([pool[n][0] for n in chunk])
                for n in chunk:
                    tasks.append(
                        ex.submit(work, n, saved.get(str(pool[n][0]["fid"])), len(chunk) > 1)
                    )
        for task in tasks:
            task.result()
    # Episode numbers in mixed folders can belong to the TV run instead.
    if published and not x.get("verifiedExtra") and not x.get("manualConfirmed"):
        m.out("subtitles")
        used = collections.defaultdict(list)
        for dst, v in published.values():
            used[v["link"], v["folder"]].append((v["number"], dst))
        for (link, folder), rows in used.items():
            for i in range(0, len(rows), 10):
                byno = dict(rows[i : i + 10])
                try:
                    for sub in qapi("subsfor", link, folder, json.dumps(list(byno)), timeout=90)[
                        "subs"
                    ]:
                        if sub["ep"] in byno:
                            addsub(sub, byno[sub["ep"]])
                except Exception:
                    tr.metric(dict(kind="subtitles", ok=False))
    if m.v["failed"] or absent:
        return "partial" if m.v["done"] else "failed"
    return "stored"


def film_transfer(ctl, x, l, pref, m, film_choice, name):
    if x.get("manualConfirmed"):
        return transfer(ctl, x, l, "download", [], pref, m)
    pool, report = pool_for(x, **pref, film_choice=film_choice)
    state, _, _ = mark_candidates(m, pool, report, [1])
    if 1 not in pool:
        return state
    folder = MOV / name
    if movie_conflict(folder):
        return "conflict"
    last = None
    for i, v in enumerate(pool[1]):
        link = v["link"]
        ensure_allowed(name, None, public_part(link))
        if shutil.disk_usage(MOV).free < v["size"] + 2 * 1024**3:
            return "space"
        if on_disk(name, None):
            return "owned"
        adjust(m, 1, v, last, i)
        last = v
        details = {}
        saved = None
        if x.get("verifiedExtra"):
            # movieget chooses the largest video in a folder, which may be another film.
            try:
                saved = pick_files([v])[str(v["fid"])]
                if not saved.get("fid") or saved["size"] != v["size"]:
                    continue
            except Exception:
                continue

        def resolve():
            if saved:
                return account_url(str(saved["fid"]))
            details.update(qapi("movieget", link, v["folder"]))
            video = details["video"]
            if video["name"] != v["name"]:
                raise ValueError("movie mismatch")
            return video["url"], video.get("cookie", "")

        make(folder)
        final = folder / (name + Path(v["name"]).suffix.lower())
        try:
            tr.fetch(
                resolve,
                final,
                v["size"],
                str(saved["fid"]) if saved else v["fid"],
                ctl.UA_DL,
                kind="movie",
                md5=saved.get("md5") if saved else "",
                cb=m.tick(1),
                check=lambda: not on_disk(name, None),
            )
        except Exception:
            continue
        m.finish(1, True)
        with contextlib.suppress(Exception):
            addsub(details.get("sub", {}), final)
        return "stored"
    m.finish(1, False)
    return "failed"


def execute(ctl, a, film_choice):
    flags = ctl.parse_flags(a)
    k = flags.get("shelf-id")
    if not isinstance(k, str) or not re.fullmatch("[0-9]{1,9}", k):
        return "denied"
    x = catalog().get(k)
    if not x:
        return "denied"
    link, name, season = target(x)
    if flags.get("link") != link or flags.get("season") != (
        str(season) if season is not None else None
    ):
        return "denied"
    if "--shelf-check" in a:
        return "ready_movie" if x["movie"] else "ready_season"
    info = read(PR / "library.json")
    l = info["library"].get(k, {})
    if k in info.get("blocked", {}) or l.get("mixed"):
        return "conflict"
    mode = flags.get("shelf-mode", "download")
    quality = flags.get("shelf-quality", "auto")
    group = flags.get("shelf-group", "")
    run = flags.get("shelf-run", "")
    ep = int(flags.get("shelf-ep", 0))
    if (
        mode not in ("preview", "download", "episode", "repair")
        or quality not in ("auto", "1080", "4k")
        or not re.fullmatch(r"[\w \u4e00-\u9fff.+&-]{0,32}", group)
    ):
        return "denied"
    if mode == "episode" and x.get("manualConfirmed") and ep not in x["manualEpisodes"]:
        return "denied"
    if season is None and mode not in ("preview", "download"):
        return "denied"
    pref = dict(quality=quality, group=group)
    if mode == "preview":
        v = profile(k, x, l, **pref, ttl=45, film_choice=film_choice if season is None else None)
        print("SHELF_PREVIEW=" + json.dumps(v, ensure_ascii=False), flush=True)
        return "preview"
    if (
        not re.fullmatch("[a-f0-9]{16}", run)
        or mode == "episode"
        and not 1 <= ep <= min(3000, x.get("ep") or 3000)
    ):
        return "denied"
    m = Meter(k + (".e%d" % ep if mode == "episode" else ""), run)
    code = "failed"
    try:
        if season is not None:
            code = transfer(ctl, x, l, mode, [ep], pref, m)
        elif l or on_disk(name, None):
            code = "owned"
        else:
            code = film_transfer(ctl, x, l, pref, m, film_choice, name)
        return code
    finally:
        m.out(code)

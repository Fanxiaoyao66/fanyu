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
            if stage == "cancelled":
                active = []
                r = n = 0
            self.v.update(updated=int(time.time()), bytes=b, rate=r, connections=n, active=active)
            tr.atomic(self.path, self.v, True)

    def select(self, ep, version, choices, switching):
        with self.mutex:
            self.v.setdefault("liveVersions", {})[str(ep)] = dict(
                versionId=version,
                choices=choices,
                canSwitch=False,
                switching=switching,
                stamp=int(time.time()),
            )
            self.out()

    def tick(self, ep):
        from shelf_slow import SlowSpeed

        speed = SlowSpeed()

        def cb(b, t, r, n):
            with self.mutex:
                now = time.monotonic()
                self.parts[ep] = (b, r, n, now)
                row = self.v.get("liveVersions", {}).get(str(ep))
                if row is not None:
                    row.update(
                        **speed.tick(b, t, r, now),
                        stamp=int(time.time()),
                        rate=r,
                        switching=False,
                        canSwitch=len(row["choices"]) > 1 and b < t,
                    )
                if now - self.last > 0.42 or b == t:
                    self.out(
                        "verifying"
                        if b == t and not any(v[1] for v in self.parts.values())
                        else "downloading"
                    )

        return cb

    def close_file(self, ep):
        # Run inside the same lock as switch admission. A late click cannot interrupt
        # validation, extraction, publication or the next episode.
        with self.mutex:
            row = self.v.get("liveVersions", {}).get(str(ep))
            if row:
                row.update(canSwitch=False, switching=False, slow=False, rate=0)
                self.out()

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


def run_7z(cmd, password, output, limit, timeout, run=""):
    import resource

    tr.checkpoint(run)
    with subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=output, stderr=subprocess.DEVNULL
    ) as proc:
        with tr.watching(proc, run):
            try:
                resource.prlimit(proc.pid, resource.RLIMIT_FSIZE, (limit, limit))
                proc.communicate((password + "\n").encode(), timeout=timeout)
            except Exception:
                tr.stop_child(proc)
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


def extract(arc, out, v, pws, manual=False, run=""):
    # Never execute self-extracting files or trust internal filenames as output paths.
    for pw in [""] + [
        s for s in pws[:6] if isinstance(s, str) and s and len(s) < 120 and "\n" not in s
    ]:
        tr.checkpoint(run)
        cmd = ["7z", "l", "-slt", "-ba", str(arc)]
        if manual:
            # A malicious archive may have an enormous directory even when its file is small.
            with tempfile.TemporaryFile(dir=arc.parent) as listing:
                if not run_7z(cmd, pw, listing, 2 * 1024**2, 45, run=run):
                    continue
                listing.seek(0)
                item = manual_member(listing.read(2 * 1024**2 + 1))
        else:
            r = tr.capture(cmd, 45, run, (pw + "\n").encode())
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
            ok = run_7z(opts, pw, f, size, 450, run=run)
            f.flush()
            os.fsync(f.fileno())
        if ok and tr.valid(out, size, video=True, run=run):
            return Path(nm).suffix.lower()
        out.unlink(missing_ok=True)
    raise ValueError("archive")


def addsub(sub, path, run=""):
    if run:
        from shelf_cancel import check, publishing

        check(run)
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
            "User-Agent": "Mozilla/5.0",
            "Referer": "https://pan.quark.cn/",
        },
    )
    req.add_unredirected_header("Cookie", sub.get("cookie", ""))
    from shelf_subtitles import valid_text

    with urllib.request.urlopen(req, timeout=35) as r:
        if run:
            chunks = []
            remaining = 16 * 1024**2
            while remaining:
                check(run)
                block = r.read(min(remaining, 128 * 1024))
                if not block:
                    break
                chunks.append(block)
                remaining -= len(block)
            check(run)
            data = b"".join(chunks)
        else:
            data = r.read(16 * 1024**2)
        if r.status != 200 or len(data) != sub.get("size") or not valid_text(data, ext):
            return False
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, suffix=".part") as f:
        f.write(data)
    tmp = Path(f.name)
    try:
        tmp.chmod(0o644)
        with publishing(run) if run else contextlib.nullcontext():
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
    return movie_check(folder)["status"] != "ready"


def transfer(ctl, x, l, mode, specific, pref, m, film_choice=None, version=""):
    from shelf_cancel import Cancelled, check, requested

    run = m.v["run"]
    try:
        check(run)
        result = _transfer(ctl, x, l, mode, specific, pref, m, film_choice, version)
        check(run)
        return result
    except Cancelled:
        pass
    except Exception:
        if not requested(run):
            raise
    m.out("cancelled")
    return "cancelled"


def _transfer(ctl, x, l, mode, specific, pref, m, film_choice, version):
    from shelf_cancel import Cancelled, check, requested, publishing

    run = m.v["run"]
    if x.get("segment") and (
        not segment_permits(x)
        or mode == "episode" and (len(specific) != 1 or not segment_permits(x, specific[0]))
    ):
        return "denied"
    _, name, sn, off, path = layout(x, l)
    movie = sn is None
    if movie:
        # Movies also use exact file picks. A folder may hold multiple encodes or other films.
        if not film_choice or mode != "download":
            return "denied"
        path = MOV / name
        status = movie_check(path)["status"]
        if l or status == "video":
            return "owned"
        if status != "ready":
            return "unsafe_directory"
    pool, report = pool_for(x, **pref, film_choice=film_choice if movie else None, run=run)
    check(run)
    all_versions = pool
    if version:
        if (movie and mode != "download") or (
            not movie and (mode != "episode" or len(specific) != 1)
        ):
            return "denied"
        number = 1 if movie else specific[0]
        exact = [v for v in pool.get(number, ()) if v["versionId"] == version]
        if len(exact) != 1:
            return "version_missing"
        # Keep the retry loop limited to this file; never fall through to another encode.
        pool = {number: exact}
    if x.get("segment"):
        # A library season can contain several parts. Never count its whole extent as this part.
        local = {n - off for n in disk(path, sn)}
        local.update(n[0] for n in l.get("episodes", []))
        local.update(l.get("disk", []))
        span = set(range(1, x["ep"] + 1))
        if mode == "episode":
            span.intersection_update(specific)
        elif x.get("st") != "FINISHED":
            span.intersection_update(x["coverage"])
        goal = sorted(span - local)
    else:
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
        check(run)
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
                    check(run)
                    with contextlib.suppress(Exception):
                        values = qapi("probe", url, timeout=90).get("passwords", [])
                passwords[url] = values
            return passwords[url]

    def current(n, v):
        check(run)
        ensure_allowed(name, sn, public_part(v["link"]))
        if path.is_symlink() or path.parent.is_symlink():
            raise ValueError("path")
        return not movie_conflict(path) if movie else n + off not in disk(path, sn)

    def worker(n, v, saved):
        fid = str(saved["fid"])
        arc = v["kind"] == "archive"

        def resolve():
            check(run)
            result = account_url(fid)
            check(run)
            return result

        stem = name if movie else "%s - S%02dE%02d" % (name, sn, n + off)
        stage = path / (
            ".fanyu-" + hashlib.sha256((fid + stem).encode()).hexdigest()[:24] + ".stage"
        )
        unpack = stage.with_suffix(".unpack")
        if not current(n, v):
            return None
        if stage.is_symlink():
            raise ValueError("path")
        with tr.temporary(run, stage, *([unpack] if arc else [])):
            if stage.exists() and not tr.valid(
                stage, v["size"], saved.get("md5"), not arc, run=run
            ):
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
                    run=run,
                )
            with publishing(run):
                m.close_file(n)
            src = stage
            ext = Path(v["name"]).suffix.lower()
            if arc:
                m.out("extracting")
                src = unpack
                if src.is_symlink() or src.exists():
                    raise ValueError("path")
                try:
                    ext = extract(
                        stage,
                        src,
                        v,
                        get_pws(v),
                        manual=isolated(x) or x.get("segment") is True or v.get("audited") is True,
                        run=run,
                    )
                except Cancelled:
                    raise
                except Exception as exc:
                    check(run)
                    src.unlink(missing_ok=True)
                    if stage.is_file() and not stage.is_symlink():
                        stage.unlink()
                    raise ValueError("archive") from exc
            committed = False
            try:
                check(run)
                try:
                    title = title_task.result(timeout=6).get(n, "") if title_task else ""
                except Exception:
                    title = ""
                check(run)
                dest = path / titles.filename(stem, title, ext)
                with (PR / "quark_sync.lock").open("a") as f:
                    fcntl.flock(f, fcntl.LOCK_EX)
                    if not current(n, v):
                        return None
                    src.chmod(0o644)

                    with publishing(run):
                        tr.publish(src, dest)
                        committed = True
                # A successful rename is permanent, even if a stop arrives immediately after.
                if arc:
                    with m.mutex:
                        m.v["unpacked"].append(n)
                return dest
            finally:
                if committed:
                    if arc:
                        with contextlib.suppress(OSError):
                            stage.unlink(missing_ok=True)
                elif not requested(run):
                    if arc:
                        src.unlink(missing_ok=True)
                    if not current(n, v):
                        stage.unlink(missing_ok=True)

    def save_batch(batch):
        check(run)
        first = batch[0]
        ensure_allowed(name, sn, public_part(first["link"]))
        try:
            result = pick_files(batch)
        except Cancelled:
            raise
        except Exception:
            result = {}
        check(run)
        return result

    published = {}

    def work(n, first_saved, retry_single):
        from shelf_cancel import SwitchVersion, watch_version, clear_switch

        old, ok, stopped, issue, attempt = None, False, False, "transfer", 0
        v = pool[n][0]
        choices = {row["versionId"]: row for row in all_versions[n] if row.get("versionId")}
        try:
            while True:
                if not current(n, v):
                    ok = not movie
                    break
                adjust(m, n, v, old, attempt)
                previous = v.get("versionId", "")
                m.select(n, previous, list(choices), bool(attempt))
                try:
                    check(run)
                    saved = first_saved if not attempt else None
                    if not saved and (attempt or retry_single):
                        saved = save_batch([v]).get(str(v["fid"]))
                    if not saved or saved.get("size") != v["size"]:
                        raise ValueError("save")
                    with watch_version(run, n, previous, choices):
                        dst = worker(n, v, saved)
                    if dst:
                        with m.mutex:
                            published[n] = (dst, v)
                    ok = bool(dst) or (not movie and not current(n, v))
                    break
                except SwitchVersion as choice:
                    check(run)
                    old, v = v, choices[choice.version]
                    attempt += 1
                    m.select(n, v["versionId"], list(choices), True)
                    clear_switch(run, n)
                except Cancelled:
                    raise
                except Exception as exc:
                    check(run)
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
                    # A failed file stays failed; only a user's explicit request may change encodes.
                    break
        except Cancelled:
            stopped = True
            raise
        finally:
            if ok:
                m.finish(n, True)
            elif not stopped and not requested(run):
                with m.mutex:
                    m.v["issues"][str(n)] = issue
                m.finish(n, False)
            with contextlib.suppress(OSError):
                clear_switch(run, n)

    batches = collections.defaultdict(list)
    for n in todo:
        v = pool[n][0]
        batches[v["link"], v["folder"]].append(n)
    with cf.ThreadPoolExecutor(max_workers=2) as ex:
        check(run)
        title_task = None if movie else ex.submit(titles.names, x, tuple(todo))
        tasks = []
        for nums in batches.values():
            for i in range(0, len(nums), 10):
                check(run)
                chunk = [n for n in nums[i : i + 10] if current(n, pool[n][0])]
                for n in nums[i : i + 10]:
                    if n not in chunk:
                        m.finish(n, not movie)
                if not chunk:
                    continue
                saved = save_batch([pool[n][0] for n in chunk])
                for n in chunk:
                    tasks.append(
                        ex.submit(work, n, saved.get(str(pool[n][0]["fid"])), len(chunk) > 1)
                    )
        for task in tasks:
            task.result()
    check(run)
    if movie and not published:
        # A concurrent library writer may have won while the transfer was in progress.
        status = movie_check(path)["status"]
        if status == "video":
            return "movie_conflict"
        if status != "ready":
            return "unsafe_directory"
    if published:
        m.out("subtitles")
        try:
            from shelf_subtitles import attach

            attach(x, published, qapi, addsub, run=run)
        except Cancelled:
            raise
        except Exception:
            tr.metric(dict(kind="subtitles", ok=False))
    if m.v["failed"] or absent:
        return "partial" if m.v["done"] else "failed"
    return "stored"


def execute(ctl, a, film_choice):
    flags = ctl.parse_flags(a)
    k = flags.get("shelf-id")
    if not isinstance(k, str) or not re.fullmatch("[0-9]{1,9}", k):
        return "denied"
    x = catalog().get(k)
    if not x:
        return "denied"
    if x.get("segment") and not segment_permits(x):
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
        mode not in ("speed", "preview", "download", "episode", "repair")
        or quality not in ("auto", "1080", "4k")
        or not re.fullmatch(r"[\w \u4e00-\u9fff.+&-]{0,32}", group)
    ):
        return "denied"
    version = flags.get("shelf-version", "")
    if "shelf-version" in flags and (
        not isinstance(version, str)
        or not re.fullmatch("[0-9a-f]{32}", version)
        or mode not in ("speed", "download" if season is None else "episode")
    ):
        return "denied"
    if mode == "episode" and isolated(x) and ep not in selected_episodes(x):
        return "denied"
    if x.get("segment") and mode in ("episode", "speed") and not segment_permits(x, ep):
        return "denied"
    if season is None and mode not in ("speed", "preview", "download"):
        return "denied"
    pref = dict(quality=quality, group=group)
    if mode == "speed":
        if not version or (isolated(x) and ep not in selected_episodes(x)):
            return "denied"
        from shelf_probe import execute as probe_speed

        return probe_speed(ctl, x, pref, film_choice, ep, version)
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
        code = transfer(ctl, x, l, mode, [ep], pref, m, film_choice, version)
        return code
    finally:
        m.out(code)

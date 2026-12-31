"""Bounded read-only Quark inspection. Cache contains metadata, never direct URLs or cookies."""

from shelf_episodes import *
from shelf_quality import version_id
from shelf_links import audit_sources, entries, ident, public_part, ref
from shelf_transfer import BASE, atomic
import subprocess, concurrent.futures as cf, fcntl, contextlib


@contextlib.contextmanager
def source_lock(tag):
    path = BASE / "cache" / ("lock-" + hashlib.sha256(tag.encode()).hexdigest())
    with path.open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def qapi(*a, body=None, timeout=150):
    from settings import quark_cmd

    cmd = quark_cmd(*a, stdin=body is not None)
    lock = contextlib.nullcontext()
    if a[0] == "shelf-pick":
        lock = source_lock("pick:" + share(public_part(body["link"])) + ":" + str(body["folder"]))
    if a[0] == "subsfor":
        lock = source_lock("sub:" + share(public_part(a[1])) + ":" + a[2])
    with lock:
        r = subprocess.run(
            cmd,
            input=json.dumps(body).encode() if body is not None else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
        )
    if r.returncode:
        raise RuntimeError("quark")
    return json.loads(r.stdout)


def inspect_link(link, ttl=2700, run=""):
    if not share(public_part(link)):
        raise ValueError("未知链接")
    key = hashlib.sha256(link.encode()).hexdigest()
    p = BASE / "cache" / (key + ".json")

    def cached():
        if p.exists() and time.time() - p.stat().st_mtime < ttl:
            data = read(p)
            if "subtitles" in data:
                return data
        return None

    data = cached()
    if data is not None:
        return data
    with source_lock("probe:" + key):
        data = cached()
        if data is not None:
            return data
        if run:
            from shelf_cancel import check

            check(run)
        j = qapi("probe", link, "--readonly")
        if j.get("error") and re.search(
            r"失效|过期|已取消|已删除|不存在|违规|禁止访问|expired|deleted|not found",
            str(j.get("message", "")),
            re.I,
        ):
            raise ShareExpired()
        if not j.get("scan_complete") or j.get("error"):
            raise ValueError("分享暂时无法核对")
        # Older external workers cannot return subtitle metadata. Do not reprobe on every request.
        j.setdefault("subtitles", [])
        atomic(p, j)
        return j


class ShareExpired(Exception):
    pass


def clean_label(s, limit=84):
    s = re.split(
        r"(?i)密码|密碼|解压码|提取码|https?[:：]|passw(?:or)?d|pwd\s*[:=]|pan\.quark|"
        r"\b(?:cookie|token|stoken|fid|auth)\s*[:=]",
        s,
    )[0]
    return (
        re.sub(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]+", " ", s).strip()[:limit]
        or "未命名版本"
    )


def public_versions(pool):
    return {
        str(n): [
            dict(
                v["details"],
                versionId=v["versionId"],
                label=v["label"],
                file=clean_label(v["name"], 200),
                size=v["size"],
                kind=v["kind"],
                sourceNo=v["source"] + 1,
                recommended=i == 0,
            )
            for i, v in enumerate(rows)
        ]
        for n, rows in pool.items()
    }


def configured(k):
    doc = PR / "personal.json"
    if not doc.exists():
        return []
    return read(doc).get("extraSources", {}).get(str(k), [])[:6]


def verified_probe(x, url, d):
    allowed = x.get("proof", {}).get(ref(url))
    if allowed is None:
        return d
    folders = []
    for f in d["folders"]:
        keep = [
            v
            for v in f["files"]
            if ref(f["path"] + "\0" + v["name"] + "\0" + str(v.get("size", 0))) in allowed
        ]
        if keep:
            folders.append(dict(f, files=keep))
    return dict(d, folders=folders)


def verified_videos(d, proof, quality, group, episodes=(1,), manual=False, *, segment=False):
    """Bind exact files only. Archives require an explicit file binding."""
    if not proof or not d.get("scan_complete") or d.get("error"):
        return {}
    allowed = set(episodes)
    picked = {}
    for f in d["folders"]:
        folder = str(f["fid"])
        if not re.fullmatch("[a-zA-Z0-9_-]+", folder):
            continue
        for v in f["files"]:
            title, size = v["name"], v.get("size", 0)
            video = v["kind"] == "video" and (
                re.search(r"\.(mkv|mp4|avi|mov|m4v|ts)\Z", title, re.I)
                or segment and title.lower().endswith(".webm")
            )
            archive = (
                manual
                and v["kind"] == "archive"
                and re.search(r"\.(exe|zip|rar|7z)\Z", title, re.I)
            )
            if not (video or archive) or size <= 0:
                continue
            fid = str(v["fid"])
            key = ref(f["path"] + "\0" + title + "\0" + str(size))
            number = proof.get(key)
            if (
                type(number) is not int
                or number not in allowed
                or not re.fullmatch("[a-zA-Z0-9_-]+", fid)
            ):
                continue
            if key in picked:
                return {}  # Same path, title and size no longer identify a unique file.
            picked[key] = dict(v, folder=folder, folderPath=f["path"], label=title, number=number)
    output = collections.defaultdict(list)
    for video in picked.values():
        output[video["number"]].append(video)
    return dict(output)


def _legacy_versions(
    x, url, d, verified, episodes, manual, film_choice, extra, quality, group, pin
):
    d = verified_probe(x, url, d)
    if verified:
        options = verified_videos(
            d, x["proof"][ref(url)], quality, group, episodes, manual, segment=x.get("segment")
        )
    elif film_choice:
        options = {}
        for folder, v in film_choice(x, d, all_versions=True):
            if not extra or matches_title(x, folder["path"], v["name"]):
                options.setdefault(1, []).append(
                    dict(
                        v,
                        folder=str(folder["fid"]),
                        folderPath=folder["path"],
                        label=v["name"],
                        number=1,
                    )
                )
    else:
        options = candidates(x, d, quality, group, pin, extra)
    proof = x.get("proof", {}).get(ref(url))
    if proof:
        paths = {str(f["fid"]): f["path"] for f in d["folders"]}
        options = {
            n: [
                v
                for v in rows
                if proof.get(ref(paths[v["folder"]] + "\0" + v["name"] + "\0" + str(v["size"])))
                == n
            ]
            for n, rows in options.items()
        }
        options = {n: vs for n, vs in options.items() if vs}
    return options


def _merge_audit(options, probe, proof, quality, group):
    """A reviewed file's local episode supersedes a guess, even on its original share."""
    exact = verified_videos(probe, proof, quality, group, proof.values(), manual=True)
    for rows in exact.values():
        for v in rows:
            v["audited"] = True
    for number, rows in options.items():
        for v in rows:
            key = ref(v["folderPath"] + "\0" + v["name"] + "\0" + str(v["size"]))
            if key not in proof:
                exact.setdefault(number, []).append(v)
    return exact


def segment_sources(x):
    """Resolve only proven files, using episode numbers local to the selected part."""
    total, coverage = x.get("ep"), x.get("coverage")
    if (
        x.get("segment") is not True
        or x.get("infoOnly")
        or x.get("movie")
        or type(total) is not int
        or not 1 <= total <= 3000
        or not isinstance(coverage, (list, tuple))
        or not coverage
        or not all(type(n) is int and 1 <= n <= total for n in coverage)
    ):
        return {}
    allowed = set(coverage)
    base = {} if x.get("auditOnly") else audit_sources(dict(x, auditProof=x.get("proof")))
    reviewed = audit_sources(x)
    result = {}
    for code in base.keys() | reviewed.keys():
        files = {} if code in x.get("auditOnlyCodes", ()) else base.get(code, {}).copy()
        files.update(reviewed.get(code, {}))
        bound = {fp: ep for fp, ep in files.items() if ep in allowed}
        if bound:
            result[code] = bound
    return result


def segment_permits(x, episode=None):
    if not x.get("segment"):
        return True
    bound = segment_sources(x)
    if episode is None:
        return bool(bound)
    return type(episode) is int and any(episode in files.values() for files in bound.values())


def pool_for(x, quality="auto", group="", pin="", ttl=2700, film_choice=None, run=""):
    segment = bool(x.get("segment"))
    if segment:
        bound = segment_sources(x)
        if not bound:
            return {}, []
        # Merge before selection so two sources of evidence cannot select one file twice.
        x = dict(x, proof=bound, auditProof={}, auditOnlyCodes=[], auditOnly=False)
    manual = x.get("manualConfirmed") is True
    verified = segment or manual or x.get("verifiedExtra") is True
    episodes = x["coverage"] if segment else x.get("manualEpisodes", []) if manual else (1,)
    audit = audit_sources(x)
    exclusive = x.get("auditOnly") is True
    restricted = set(x.get("auditOnlyCodes", x.get("auditProof") or {}))
    refs = []
    for url, extra in entries(x, [] if verified or exclusive else configured(x["id"])):
        code = ref(url)
        if exclusive or code in restricted:
            if extra or code not in audit:
                continue
        elif verified and (extra or not (x.get("proof", {}).get(code) or code in audit)):
            continue
        refs.append((url, extra))

    def inspect(row):
        if run:
            from shelf_cancel import check

            check(run)
        url, extra = row
        try:
            ensure_allowed(x["n"], x.get("season") if not x["movie"] else None, public_part(url))
        except ValueError:
            return {}, "blocked"
        try:
            d = inspect_link(url, ttl, run=run)
        except ShareExpired:
            return {}, "expired"
        except Exception:
            return {}, "unavailable"
        try:
            original = d
            code = ref(url)
            options = {}
            legacy = not verified or code in x.get("proof", {})
            if not exclusive and code not in restricted and legacy:
                try:
                    options = _legacy_versions(
                        x,
                        url,
                        d,
                        verified,
                        episodes,
                        manual or segment,
                        film_choice,
                        extra,
                        quality,
                        group,
                        pin,
                    )
                except (KeyError, TypeError, ValueError):
                    if code not in audit:
                        raise
            if code in audit:
                options = _merge_audit(options, original, audit[code], quality, group)
            if not options:
                return {}, "mismatch"
            for no, rows in options.items():
                for v in rows:
                    if segment:
                        # A source labelled 13 may be episode 1 here. Subtitles follow the file.
                        v["logical"] = no
                        v["number"] = epnum(v["name"]) or 0
                        v["label"] = v["folderPath"].rsplit("/", 1)[-1] or v["name"]
                    v.update(
                        link=url,
                        season=x["season"],
                        passwords=d.get("passwords", []),
                        label=clean_label(v["label"]),
                    )
                    v["versionId"] = version_id(x["id"], no, v)
                    external = ""
                    if original.get("subtitles"):
                        with contextlib.suppress(Exception):
                            from shelf_subtitles import hints

                            external = hints(x, v, original)
                    if external or verified or film_choice or v.get("audited"):
                        annotate(v, quality, group, x.get("dur"), pin, external)
            return options, "ok"
        except Exception:
            return {}, "mismatch"

    pool = collections.defaultdict(list)
    report = []
    if refs:
        with cf.ThreadPoolExecutor(max_workers=3) as ex:
            for i, ((url, extra), (options, state)) in enumerate(zip(refs, ex.map(inspect, refs))):
                report.append(
                    dict(ref=ref(url), extra=extra, status=state, episodes=sorted(options))
                )
                for n, rows in options.items():
                    for v in rows:
                        if not any(
                            ident(y["link"]) == ident(url) and y["fid"] == v["fid"] for y in pool[n]
                        ):
                            pool[n].append(dict(v, source=i))
    for rows in pool.values():
        rows.sort(key=lambda f: f["rank"], reverse=True)
    return dict(pool), report


def fingerprint(v):
    return ref("\0".join(map(str, [ident(v["link"]), v["folder"], v["fid"], v["name"], v["size"]])))


def profile(k, x, l, quality="auto", group="", pin="", ttl=2700, film_choice=None):
    pool, report = pool_for(x, quality, group, pin, ttl, film_choice)
    top = {n: rows[0] for n, rows in pool.items()}
    have = {a[0] for a in l.get("episodes", [])} | set(l.get("disk", []))
    if isolated(x) or (x.get("segment") and top):
        _, name, sn, offset, path = layout(x, l)
        if sn is not None:
            have.update(n - offset for n in disk(path, sn) if n - offset in top)
        elif on_disk(name, None):
            have.add(1)
    if film_choice and l:
        have.add(1)
    picks = [v for n, v in top.items() if n not in have]
    labels = collections.Counter(v["label"] for v in top.values())
    status = (
        "ok"
        if top
        else "expired"
        if report and all(z["status"] == "expired" for z in report)
        else "unavailable"
        if any(z["status"] == "unavailable" for z in report)
        else "mismatch"
    )
    return dict(
        stamp=int(time.time()),
        available=sorted(top),
        versions=public_versions(pool),
        externalEpisodes=sorted(n for n, v in top.items() if v["details"]["external"]),
        episodeSizes={str(n): v["size"] for n, v in top.items()},
        size=sum(v["size"] for v in picks),
        archives=sum(v["kind"] == "archive" for v in picks),
        archiveEpisodes=sorted(n for n, v in top.items() if v["kind"] == "archive"),
        alternatives={str(n): len(r) for n, r in pool.items() if len(r) > 1},
        sources=report,
        sourceState=status,
        signatures={
            str(n): ref("|".join(sorted(fingerprint(v) for v in r))) for n, r in pool.items()
        },
        releases=[t for t, count in labels.most_common(3)],
    )

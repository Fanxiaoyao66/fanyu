"""Validate split TV releases against local inventory. No provider calls or queue writes."""

from collections import defaultdict
import re

import shelf_match as match
from shelf_links import ref

ROUTE = re.compile(r"tv/([1-9]\d*)(?:/season/([1-9]\d*)(?:/episode/([1-9]\d*))?)?")
VIDEO = re.compile(r"\.(?:mkv|mp4|avi|mov|ts|m4v|webm)$", re.I)


def span(x):
    """Return (TMDB show, season, first, last), with inclusive season-relative numbers."""
    m = ROUTE.fullmatch(x["ids"][3] or "")
    total = x.get("ep")
    if not m or type(total) is not int or not 1 <= total <= 3000:
        return None
    first = int(m[3] or 1)
    return m[1], int(m[2] or 1), first, first + total - 1


def season_size(tid, sn):
    p = match.DATA / "anime-meta" / "cache" / ("tv_" + tid + ".json")
    try:
        return next(
            (
                count
                for n, _, count in match.read(p).get("seasons", [])
                if n == sn and type(count) is int
            ),
            0,
        )
    except (OSError, ValueError, TypeError):
        return 0


def inventory_files(code, inv):
    """Ignore partial snapshots and untrusted or expired shares. Index each folder only once."""
    if (
        not re.fullmatch("[a-f0-9]{16}", code)
        or code not in inv.known
        or code in inv.inactive
    ):
        return {}
    try:
        source = match.read(inv.home / (code + ".json"))
    except (OSError, ValueError):
        return {}
    if source.get("partial"):
        return {}
    return {
        ref(path + "\0" + name + "\0" + str(size)): name
        for path, files in source.get("folders", {}).items()
        for name, size in files
        if size > 0 and VIDEO.search(name)
    }


def apply(idx, snapshot, manual, inv=None, *, urls=None, sources=None, audit_db=None):
    """Use the same evidence for public coverage and the worker's private allowlist."""
    refs = snapshot.get("refs", {})
    segments = {
        k: x
        for k, x in idx.items()
        if (refs.get(k, {}).get("segment") or x.get("segment"))
        and not (match.isolated(x) or x.get("verifiedExtra"))
    }
    if not segments:
        return
    from shelf_manual import Inventory, claims
    from shelf_episodes import epnum
    from shelf_seasons import marked_seasons

    inv = inv or Inventory(urls)
    reviewed = {}
    if any(x.get("audit") for x in segments.values()):
        import shelf_audit

        db = audit_db if audit_db is not None else shelf_audit.load()
        if db:
            reviewed = shelf_audit.materialize(idx, db, inv, manual)
    reserved = claims(manual)
    bounds = defaultdict(list)
    owners = defaultdict(set)
    for k, x in idx.items():
        r = span(x)
        if r and not x.get("manualConfirmed"):
            bounds[r[:2]].append((k, r[2], r[3]))
    for k, rec in refs.items():
        for code, group in rec.get("refs", {}).items():
            for fp in group.get("files", {}):
                owners[code, fp].add(k)
    files = {}
    limits = {}
    for k, x in segments.items():
        rec = refs.get(k, {})
        x.update(segment=True, infoOnly=True, coverage=[], shareCount=0)
        if sources is not None:
            x["proof"] = {}
        r = span(x)
        if (
            not r
            or not rec.get("segment")
            or rec.get("type") != "TV"
            or x.get("fmt") not in {"TV", "TV_SHORT", "ONA", "WEB"}
        ):
            continue
        tid, sn, first, last = r
        if (
            rec.get("root") != "tv/" + tid
            or rec.get("season") != sn
            or x.get("partStart", first) != first
            or (x.get("conf") or 0) < 0.6
        ):
            continue
        x.update(seasonNo=sn, partStart=first)
        if (tid, sn) not in limits:
            limits[tid, sn] = season_size(tid, sn)
        if last > min(3000, limits[tid, sn]) or any(
            other != k and a <= last and first <= b for other, a, b in bounds[tid, sn]
        ):
            continue
        proof = {}
        for code, group in rec.get("refs", {}).items():
            if code not in files:
                files[code] = inventory_files(code, inv)
            for fp, n in group.get("files", {}).items():
                name = files[code].get(fp)
                if (
                    not name
                    or (code, fp) in reserved
                    or owners[code, fp] != {k}
                    or type(n) is not int
                    or not 1 <= n <= x["ep"]
                    or marked_seasons(name) - {sn}
                    or epnum(name) not in (n, first + n - 1)
                ):
                    continue
                proof.setdefault(code, {})[fp] = n
        # Supplemental reviews can verify additional releases on an existing share.
        for f in reviewed.get(k, []):
            code, fp, n = f["code"], f["fp"], f["episode"]
            if (
                code in inv.known
                and VIDEO.search(f["name"])
                and 1 <= n <= x["ep"]
                and not (owners.get((code, fp), set()) - {k})
                and not marked_seasons(f["name"]) - {sn}
            ):
                proof.setdefault(code, {})[fp] = n
        if not proof:
            continue
        if sources is not None:
            # Original catalog shares can be the same shares seen by discovery.
            # Keep their order but never retain an unscoped share as a fallback.
            originals = {ref(row["quark"]): row for row in sources[k]}
            order = [code for code in originals if code in proof]
            order.extend(
                sorted(
                    proof.keys() - originals.keys(), key=lambda c: (-len(proof[c]), c)
                )
            )
            sources[k] = [
                dict(quark=urls[c], name=originals.get(c, {}).get("name") or x["n"])
                for c in order
            ]
            x["proof"] = proof
            if x.get("auditProof"):
                # The scoped proof above already incorporated eligible rows.
                x["auditProof"] = {}
                x["auditOnlyCodes"] = []
        x["coverage"] = sorted({n for group in proof.values() for n in group.values()})
        x["shareCount"] = len(proof)
        x.pop("infoOnly", None)


def require_proof(x):
    """Guard direct API callers even if an old UI still shows the button."""
    r = span(x)
    if (
        not r
        or x.get("infoOnly")
        or not x.get("coverage")
        or not x.get("proof")
        or not x.get("candidates")
        or x.get("movie")
        or not x.get("tid")
        or r[:3] != (x["tid"], x.get("sn"), x.get("first"))
        or x.get("season") != r[1]
        or not x["proof"].get(ref(x["candidates"][0]["quark"]))
    ):
        raise ValueError("分篇范围或片源仍需核对")


def bind_folders(idx, library):
    """Prefer one existing Jellyfin season root for an unstarted part, never relocate media."""
    roots = defaultdict(set)
    for k, row in library.items():
        other = idx.get(k)
        name = row.get("folder")
        if (
            other
            and other.get("segment")
            and other.get("tid")
            and not row.get("mixed")
            and row.get("episodes")
            and row.get("season") == other["sn"]
            and row.get("offset") == other["first"] - 1
            and name
            and name not in {".", ".."}
            and "/" not in name
            and "\\" not in name
            and "[Fanyu-" not in name
        ):
            roots[other["tid"], other["sn"]].add(name)
    for k, x in idx.items():
        if not x.get("segment"):
            continue
        x.pop("siblingFolder", None)
        names = roots.get((x["tid"], x["sn"]))
        if names and len(names) == 1 and k not in library:
            x["siblingFolder"] = next(iter(names))


def refresh():
    """Refresh the display in an upgraded installation without scheduling a provider scan."""
    import gzip
    import json
    from shelf_manual import atomic, exclusive, ledger, packed

    page_path = match.SITE / "catalog.js"
    snapshot = match.PR / "series.json"
    if not (snapshot.is_file() and page_path.is_file()):
        return False
    with exclusive():
        data = match.read(snapshot)
        if not any(row.get("segment") for row in data.get("refs", {}).values()):
            return False
        prior = page_path.read_bytes()
        page = json.loads(prior.split(b"=", 1)[1][:-1])
        rows = {str(x["id"]): x for x in page["items"]}
        apply(rows, data, ledger())
        buf = b"window.SHELF=" + packed(page) + b";"
        if buf == prior:
            return False
        if b"pan.quark.cn" in buf:
            raise ValueError("公开目录含有私有分享链接")
        gz = match.SITE / "catalog.js.gz"
        old = gz.read_bytes() if gz.is_file() else None
        try:
            atomic(gz, gzip.compress(buf, compresslevel=5, mtime=0))
            atomic(page_path, buf)
        except Exception:
            if old is None:
                gz.unlink(missing_ok=True)
            else:
                atomic(gz, old)
            raise
        return True

"""Review an offline, fingerprinted manifest. Never queue or probe a media file."""

import argparse
from collections import Counter
from copy import deepcopy
import datetime
import gzip
import hashlib
from html import unescape
import json
import math
import os
from pathlib import Path
import re
import time

import shelf_audit as audit
import shelf_manual as manual
import shelf_match as match
from shelf_wait import Reject


FIXES = {"584833": (187217, 198720, 62987), "504950": (161410, 179706, 59369)}
VIDEO = re.compile(r"\.(?:mp4|mkv|avi|m4v|mov|ts)$", re.I)
META = match.DATA / "anime-meta"


def text(s, n=160):
    if not isinstance(s, str):
        return ""
    value = re.sub(
        r"(?i)https?://\S+|pan\.quark\.cn\S*|<[^>]*>|[\x00-\x1f\u202a-\u202e\u2066-\u2069]",
        " ",
        unescape(s),
    )
    return " ".join(value.split())[:n]


def number(n, default=0):
    return n if type(n) is int and 0 < n < 1_000_000_000 else default


def page():
    return json.loads((match.SITE / "catalog.js").read_bytes().split(b"=", 1)[1][:-1])


def export(snapshot):
    cases = {}
    for key, c in snapshot.get("reviewEvidence", {}).items():
        cases[key] = dict(
            owner=c["owner"],
            type=c["type"],
            season=c["season"],
            candidates=c["candidates"],
            files=[
                dict(
                    id=audit.uid(f),
                    path=f["path"],
                    name=f["name"],
                    size=f["size"],
                    episode=f.get("episode", 0),
                )
                for f in c["files"]
            ],
        )
    return dict(version=1, at=snapshot["at"], cases=cases, works={}, files={})


def load_metadata(wanted):
    # Use the local platform snapshot only. Do not query the media provider.
    import shelf_build
    import duckdb

    root = META / "week.duckdb"
    if not root.is_file():
        raise Reject("请先建立 AniList 本地资料库")
    db = duckdb.connect(
        str(root),
        read_only=True,
        config={
            "threads": 1,
            "memory_limit": "300MB",
            "enable_external_access": False,
            "allow_unsigned_extensions": False,
        },
    )
    found = {}
    try:
        cur = db.execute("select id,payload from public.anilist_catalog")
        while True:
            rows = cur.fetchmany(128)
            if not rows:
                break
            for key, blob in rows:
                if str(key) in wanted:
                    z = json.loads(blob)
                    if str(z.get("id")) == str(key):
                        found[str(key)] = z
    finally:
        db.close()
    bg = match.read(META / "bg.json") if (META / "bg.json").exists() else []
    mal = match.read(META / "mal.json") if (META / "mal.json").exists() else {}
    recent = match.read(META / "recent.json") if (META / "recent.json").exists() else {}
    return found, {str(q["bg"]): q for q in bg}, mal, recent


def details(q, z, bg, mal, recent, images):
    code = str(z["id"])
    title = z.get("title") or {}
    j = text(title.get("native") or q.get("j"))
    cname = text(q.get("title")) or j or text(title.get("romaji"))
    fmt = z.get("format")
    year = (z.get("startDate") or {}).get("year")
    if not (
        cname
        and number(year)
        and fmt in {"TV", "TV_SHORT", "MOVIE", "SPECIAL", "ONA", "OVA", "MUSIC"}
    ):
        raise Reject("作品资料缺失")
    ep = number(z.get("episodes"))
    if not ep or ep > 3000:
        raise Reject("分集资料不完整")
    b = number(q.get("bg"))
    info = bg.get(str(b), {})
    if b and info and info.get("jp") and match.norm(info["jp"]) != match.norm(j):
        if match.norm(j) not in {match.norm(t) for t in (info.get("alias") or [])}:
            info = {}
            b = 0
    m = number(z.get("idMal"))
    r = recent.get(code, {})
    mrow = mal.get(str(m), {}) if m else {}
    if str(mrow.get("al") or code) != code:
        mrow = {}

    def score(row, scale):
        a = row.get("score")
        count = number(row.get("count"))
        return [
            a if type(a) in (int, float) and 0 < a <= scale else None,
            count,
            text(row.get("date"), 10),
            "work",
        ]

    ratings = [score(r, 100), score(mrow, 10), score(info, 10), [None, 0, None, None]]
    votes = [
        (v * (1 if i == 0 else 10), math.log1p(n))
        for i, (v, n, *_) in enumerate(ratings)
        if v and n
    ]
    weight = sum(v for _, v in votes)
    combined = round(sum(s * n for s, n in votes) / weight, 1) if weight else None
    genres = [text(t) for t in z.get("genres") or []]
    adult = "Hentai" in genres or z.get("isAdult") is True
    urls = []
    for size in ("large", "extraLarge", "medium"):
        url = (z.get("coverImage") or {}).get(size) or ""
        if re.fullmatch(
            r"https://s4?\.anilist\.co/[a-zA-Z0-9_./-]+\.(?:jpg|jpeg|png|webp)", url
        ):
            urls.append(url)
    poster = ""
    if urls:
        poster = hashlib.sha256(urls[0].encode()).hexdigest()[:24]
        images[poster] = urls
    sd = z.get("startDate") or {}
    date = str(year)
    if sd.get("day") and sd.get("month"):
        date = f"{year}-{sd['month']:02d}-{sd['day']:02d}"
    intro = text(info.get("summary"), 950)
    aliases = [
        text(t)
        for t in [*title.values(), *(q.get("alt") or []), *(z.get("synonyms") or [])]
    ]
    aliases = [s for s in dict.fromkeys(aliases) if s and s not in {cname, j}][:15]
    return dict(
        n=cname,
        j=j,
        alt=aliases,
        year=str(year),
        date=date,
        g=genres,
        s=combined,
        c=round(min(0.95, weight / 32), 3),
        t={},
        ids=[int(code), m or None, b or None, None],
        r=ratings,
        read=dict(s=0, c=0, r=0),
        conf=1,
        poster=poster,
        intro=intro or text(z.get("description"), 950),
        source="Bangumi" if intro else "AniList",
        cast=[[text(a, 90), text(b, 320)] for a, b in (info.get("chars") or [])[:16]],
        fmt=fmt,
        ep=ep,
        dur=number(z.get("duration")) or None,
        studio=[
            text(v.get("name"), 70)
            for v in (z.get("mainStudios") or {}).get("nodes", [])
            if v.get("name")
        ],
        st=z.get("status"),
        lvl=3 if "Hentai" in genres else 2 if adult else 0,
        flags=[],
        mask=adult,
        wt=0,
        disputed=False,
    )


def compile_plan(plan, snapshot, pg, inv, records, metadata, prior=None):
    if (
        plan.get("version") != 1
        or not snapshot.get("at")
        or plan.get("at") != snapshot["at"]
    ):
        raise Reject("巡检快照已变更，需重新导出后核对")
    db = (
        deepcopy(prior)
        if prior
        else dict(version=1, works={}, files={}, images={}, fixes={})
    )
    db["at"] = int(time.time())
    al, bg, mal, recent = metadata
    idx = {str(x["id"]): x for x in pg["items"] if not x.get("manualConfirmed")}
    seen = {x["ids"][0]: k for k, x in idx.items() if x["ids"][0]}
    for k, (old, aid, mid) in FIXES.items():
        x = idx.get(k)
        z = al.get(str(aid), {})
        if not x or x["ids"][0] != old or aid in seen or z.get("idMal") != mid:
            continue
        if match.norm(x["j"]) != match.norm((z.get("title") or {}).get("native")):
            continue
        if str((z.get("startDate") or {}).get("year")) != str(x["year"]):
            continue
        fields = details(
            dict(title=x["n"], bg=int(k)), z, bg, mal, recent, db["images"]
        )
        fields["ids"][3] = x["ids"][3]
        fields["seasonNo"] = 0 if "/season/0/" in str(x["ids"][3]) else 1
        fields["r"][3] = x["r"][3]
        db["fixes"][k] = dict(old=old, al=aid, j=x["j"], fields=fields)
    audit.correct(pg, db)
    seen = {x["ids"][0]: k for k, x in idx.items() if x["ids"][0]}
    existing_mal = {str(x["ids"][1]) for x in idx.values() if x["ids"][1]}
    origins = {}
    skips = Counter()
    # A movie route can cover a multi-file anthology. Do not collapse those files to episode 1.
    split = {
        str(d.get("target"))
        for d in plan["files"].values()
        if d.get("status") == "known"
        and number(d.get("episode")) > 1
        and str(
            (idx.get(str(d.get("target"))) or {}).get("ids", [None] * 4)[3]
        ).startswith("movie/")
    }
    for code, q in plan.get("works", {}).items():
        if not re.fullmatch(r"[1-9][0-9]{0,6}", code):
            raise Reject("候选编号无效")
        z = al.get(code, {})
        if int(code) in seen:
            origins[code] = seen[int(code)]
            continue
        if (
            not z
            or z.get("status") not in ("FINISHED", "RELEASING")
            or str(z.get("idMal")) in existing_mal
            or str(z.get("episodes")) != str(q.get("ep"))
            or str((z.get("startDate") or {}).get("year")) != str(q.get("year"))
            or q.get("fmt") != z.get("format")
        ):
            skips["identity"] += 1
            continue
        k = str(800_000_000 + int(code))
        if (
            k in idx
            or k in db["works"]
            and db["works"][k]["item"]["ids"][0] != int(code)
        ):
            skips["id_collision"] += 1
            continue
        try:
            x = details(q, z, bg, mal, recent, db["images"])
        except Reject:
            skips["metadata"] += 1
            continue
        if x["ids"][2] and str(x["ids"][2]) in idx:
            x["ids"][2] = None
        if x["fmt"] == "MOVIE" and x["ep"] > 1:
            x.update(releaseFormat="MOVIE", fmt="SPECIAL")
        sn = number(q.get("seasonNo"))
        if sn > 99:
            raise Reject("季号无效")
        owner = str(q.get("owner") or "")
        if owner not in idx:
            owner = ""
        x.update(
            id=int(k),
            seasonNo=sn,
            partStart=number(q.get("partStart"), 1),
            auditOnly=True,
            discovered=True,
        )
        db["works"][k] = dict(item=x, owner=owner, group=text(q.get("group"), 60))
        origins[code] = k
    evidence = snapshot.get("reviewEvidence", {})
    known = {}
    for case, c in evidence.items():
        for f in c["files"]:
            known[case, audit.uid(f)] = f
    taken = manual.claims(records)
    for key, d in plan["files"].items():
        c = d["caseId"]
        f = known.get((c, key))
        if not f:
            raise Reject("核对文件已变化")
        if manual.file_key(f) in taken:
            skips["manual"] += 1
            continue
        st = d["status"]
        target = str(d.get("target") or "")
        ep = d.get("episode")
        if st not in ("match", "known", "check", "extra", "blocked"):
            raise Reject("核对结论无效")
        rec = dict(
            status=st, title=text(d.get("title")), reason=text(d.get("reason"), 300)
        )
        if st in ("match", "known"):
            k = origins.get(target) if st == "match" else target
            x = idx.get(k) or db["works"].get(k, {}).get("item")
            if not x:
                skips["missing"] += 1
                rec.update(status="check", reason="目标资料需要再次核对")
            elif (
                evidence[c].get("partial")
                or inv.reason(f)
                or not VIDEO.search(f["name"])
                or not number(ep)
                or ep > (x.get("ep") or 3000)
                or x["fmt"] == "MOVIE"
                and ep != 1
                and k not in split
            ):
                skips["file"] += 1
                rec.update(status="check", reason="需复核文件类型、目录状态或季内集号")
            else:
                if st == "match" and int(target) != x["ids"][0]:
                    raise Reject("目标平台编号不一致")
                rec.update(
                    {name: f[name] for name in ("code", "fp", "name", "path", "size")}
                )
                rec.update(
                    target=k,
                    al=x["ids"][0],
                    episode=ep,
                    status="match" if k in db["works"] else "known",
                )
        if (
            db["files"].get(key, {}).get("target")
            and rec.get("target") != db["files"][key]["target"]
        ):
            raise Reject("已有核对记录的目标发生变化，保留原记录")
        db["files"][key] = rec
    # Preserve existing library and watch targets. Isolate only otherwise ambiguous, unowned works.
    libpath = match.PR / "library.json"
    library = match.read(libpath) if libpath.is_file() else {}
    personal = match.PR / "personal.json"
    state = match.read(personal) if personal.is_file() else {}
    isolates = db.setdefault("isolated", {})
    for rec in db["files"].values():
        if rec.get("status") != "known":
            continue
        k = rec["target"]
        if (
            k in library.get("library", {})
            or k in state.get("waiting", {})
            or state.get("jobs", {}).get(k, {}).get("auto")
        ):
            continue
        if k in split or library.get("blocked", {}).get(k) in (
            "特别篇或版本需要核对",
            "分篇集号需要核对",
            "资源标题与季号有冲突",
            "电影与剧集标记冲突",
        ):
            isolates[k] = rec["al"]
    print(
        "validation",
        dict(skips),
        "decisions",
        dict(Counter(f["status"] for f in db["files"].values())),
    )
    return db


def publish(db, pg, snapshot, records, inv, commit):
    # Preview and apply share the exact projection. Revalidate before the first write.
    manual.project(pg, snapshot, records, inv, audit_db=db)
    payload = b"window.SHELF=" + manual.packed(pg) + b";"
    if b"pan.quark.cn" in payload:
        raise Reject("公开目录包含私有链接")
    print(
        "audit",
        pg["discovery"].get("audit"),
        "items",
        len(pg["items"]),
        "remaining",
        len(pg["discovery"]["review"]),
        "fixes",
        len(db["fixes"]),
    )
    if not commit:
        return
    if (
        match.read(match.PR / "series.json").get("at") != snapshot["at"]
        or records != manual.ledger()
    ):
        raise Reject("核对记录已变化，请稍后重试")
    batch = [
        (match.PR / "audit-v1.json", manual.packed(db)),
        (
            match.SITE / "catalog.js.gz",
            gzip.compress(payload, compresslevel=5, mtime=0),
        ),
        (match.SITE / "catalog.js", payload),
    ]
    old = []
    try:
        for path, raw in batch:
            old.append((path, path.read_bytes() if path.exists() else None))
            manual.atomic(path, raw)
        catalog = match.catalog()
        if len(catalog) != len(pg["items"]):
            raise Reject("目录编号冲突")
        for x in catalog.values():
            if (
                x.get("auditOnly")
                and not x.get("infoOnly")
                and x.get("coverage") != x.get("auditEpisodes")
            ):
                raise Reject("可用集号与核对结果不一致")
    except Exception:
        for path, raw in reversed(old):
            if raw is None:
                path.unlink(missing_ok=True)
            else:
                manual.atomic(path, raw)
        raise


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("export", "check", "apply", "covers"))
    parser.add_argument("file", nargs="?")
    opts = parser.parse_args()
    if opts.mode == "covers":
        import shelf_build
        import concurrent.futures

        images = audit.load().get("images", {})
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            print(dict(Counter(pool.map(shelf_build.cache, images.items()))))
        return
    if not opts.file:
        parser.error("需要指定核对文件")
    with manual.exclusive():
        snapshot = match.read(match.PR / "series.json")
        if opts.mode == "export":
            with Path(opts.file).open("xb") as out:
                out.write(manual.packed(export(snapshot)))
            return
        pg = page()
        inv = manual.Inventory()
        plan = match.read(Path(opts.file))
        prior = audit.load()
        wanted = set(plan.get("works", {})) | {str(f[1]) for f in FIXES.values()}
        metadata = load_metadata(wanted)
        records = manual.ledger()
        db = compile_plan(plan, snapshot, pg, inv, records, metadata, prior)
        publish(db, pg, snapshot, records, inv, opts.mode == "apply")


if __name__ == "__main__":
    main()

"""Publish a KDocs delta without rebuilding metadata or touching media files."""

import datetime as dt
import gzip
import hashlib
import json
import os
import re
import shutil
import tempfile
from contextlib import suppress
from pathlib import Path

import shelf_history as h
from settings import DATA, SITE
from shelf_index import public, overlay
from shelf_match import catalog as load_index, read
from shelf_wait import Reject

SELECTION = DATA / "anime-meta/selected.json"
PAGE = SITE / "catalog.js"
FILES = (h.CAT, h.OVER, SELECTION, SITE / "catalog.js.gz", PAGE)
PUBLISHING = h.ROOT / "publishing"


def put(path, raw):
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".weekly-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def initialize():
    h.ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    with h.connect(init=True) as db:
        if PUBLISHING.exists():
            rid = int((PUBLISHING / "run").read_text("ascii"))
            row = db.execute("select status from runs where id=?", (rid,)).fetchone()
            if not row or row["status"] != "ok":
                restore()
            else:
                discard()
        db.execute(
            "update runs set status='failed',message=?,ended=? where status='running'",
            ("服务重启，上一轮未完成，请重试", h.now()),
        )


def discard():
    # Move the recovery marker out of the way before deleting any files.
    with tempfile.TemporaryDirectory(dir=h.ROOT) as d:
        os.replace(PUBLISHING, Path(d) / "done")


def restore():
    for p in FILES:
        put(p, (PUBLISHING / p.name).read_bytes())
    discard()


def publish(rid, payload):
    with tempfile.TemporaryDirectory(dir=h.ROOT) as d:
        temp = Path(d) / "before"
        temp.mkdir()
        for p in FILES:
            shutil.copyfile(p, temp / p.name)
        (temp / "run").write_text(str(rid), "ascii")
        os.replace(temp, PUBLISHING)
    try:
        for p in FILES:
            put(p, payload[p])
        # Verify that the server can load the new catalog before committing the run.
        index = load_index()
        with h.connect() as db:
            h.finish(db, rid)
    except Exception:
        restore()
        raise
    with suppress(OSError):
        discard()
    return index


def load_page():
    raw = PAGE.read_bytes()
    if not raw.startswith(b"window.SHELF=") or not raw.endswith(b";"):
        raise ValueError("catalog format")
    return json.loads(raw.partition(b"=")[2][:-1])


def placeholder(r, extra, images):
    """Only verified identifiers and names. Full metadata refresh adds ratings and tags."""
    k = r["kdocs_id"]
    sn = 0 if r["media_type"] == "movie" else 1
    route = r["kdocs_route"]
    if "/season/" in route:
        sn = int(route.split("/season/")[1].split("/")[0])
    rec = dict(
        uid="bgm:" + str(k),
        bangumi_id=k,
        al_id=r["al_id"],
        mal_id=r["kdocs_mal"],
        tmdb_id=r["tmdb_id"],
        tmdb_route=route,
        media_type=r["media_type"],
        canonical_name=r["name"],
        original_name=r["original_name"],
        year=r["year"],
        date=r["kdocs_begin"],
        combined=None,
        reliability=0,
        match_confidence=1,
        ai_inputs={},
        ai_tags={},
        al_genres=[],
        ratings={},
        content=dict(level=0, flags=[], mask=False, welfare=0, disputed=False),
        sequel=sn > 1,
        rating_sources=0,
    )
    item = dict(
        id=k,
        n=r["name"],
        j=rec["original_name"],
        alt=[],
        year=r["year"],
        date=rec["date"],
        ids=[rec["al_id"], rec["mal_id"], k, route],
        r=[[None, 0, None, "work"] for _ in range(4)],
        g=[],
        s=None,
        c=0,
        t={},
        read={},
        conf=1,
        poster="",
        intro="",
        source="",
        cast=[],
        studio=[],
        fmt=r["kdocs_type"],
        ep=None,
        dur=None,
        st=None,
        lvl=0,
        flags=[],
        mask=False,
        wt=0,
        disputed=False,
    )
    # Enrichment is optional. Do not infer scores or content tags when a service is offline.
    if extra:
        genres = [v for v in extra.get("genres") or [] if isinstance(v, str)]
        level = 3 if "Hentai" in genres else 2 if extra.get("isAdult") else 0
        item.update(
            g=genres,
            lvl=level,
            mask=level >= 2,
            st=extra.get("status"),
            ep=extra.get("episodes"),
            dur=extra.get("duration"),
        )
        rec["al_genres"] = genres
        rec["content"].update(level=level, mask=level >= 2)
        poster = (extra.get("coverImage") or {}).get("large") or ""
        if re.fullmatch(r"https://s4?\.anilist\.co/[a-zA-Z0-9_./-]+\.(jpg|png|webp|jpeg)", poster):
            item["poster"] = hashlib.sha256(poster.encode()).hexdigest()[:24]
            images[item["poster"]] = poster
            rec["poster"] = poster
    return rec, item, dict(sn=sn, fmt=r["kdocs_type"])


def prepare(before, after, meta, page, details):
    prior = {h.fp(r) for r in before}
    keep = {h.fp(r) for r in after}
    records = meta["records"]
    sel = read(SELECTION)
    indexed = {x["id"]: x for x in page["items"]}
    discovered = overlay()
    for key in prior - keep:
        old = records.pop(key)
        k = old["bangumi_id"]
        if not any(v.get("bangumi_id") == k for v in records.values()) and not indexed.get(
            k, {}
        ).get("discovered"):
            removed = indexed.pop(k, None)
            if (
                removed
                and removed.get("poster")
                and not any(v.get("poster") == removed["poster"] for v in indexed.values())
            ):
                page.get("images", {}).pop(removed["poster"], None)
            page["hero"].pop(str(k), None)
            sel.pop(str(k), None)
    for row in after:
        ident = h.fp(row)
        if ident in prior:
            continue
        rec, x, q = placeholder(row, details.get(row["al_id"]), page.setdefault("images", {}))
        records[ident] = rec
        sel.setdefault(str(x["id"]), q)
        indexed.setdefault(x["id"], x)
    if not indexed:
        raise Reject("目录为空，已停止发布")
    for x in indexed.values():
        x.pop("seriesKey", None)
        x.pop("kdocsAdded", None)
    stamp = dt.datetime.now(h.ZONE).replace(tzinfo=None).isoformat(timespec="seconds")
    works = {r["bangumi_id"] for r in records.values() if r.get("uid")}
    matched = sum(1 for r in after if records.get(h.fp(r), {}).get("uid"))
    meta["metrics"].update(
        entries=len(after), works=len(works), matched=matched, hold=len(after) - matched
    )
    page["time"] = stamp
    page["items"] = list(indexed.values())
    page["metrics"].update(entries=len(after), matched=matched, hold=len(after) - matched)
    public(page, discovered, sel, {str(k) for k, x in indexed.items() if x.get("discovered")})
    for row in after:
        if row.get("kdocs_id") in indexed and row.get("kdocs_added"):
            indexed[row["kdocs_id"]]["kdocsAdded"] = row["kdocs_added"]

    def encode(data):
        return h.dump(data).replace("<", r"\u003c").encode()

    buf = b"window.SHELF=" + encode(page) + b";"
    return {
        h.CAT: encode(after),
        h.OVER: encode(meta),
        SELECTION: encode(sel),
        PAGE: buf,
        SITE / "catalog.js.gz": gzip.compress(buf, compresslevel=5, mtime=0),
    }


def reverse(current, delta, personal, overlay):
    rows = {h.fp(x): x for x in current}
    if len(rows) != len(current):
        raise ValueError("duplicate identities")
    remove = set()
    changes = {k: [] for k in h.BUCKETS}
    for prior, after in delta:
        fp = h.fp(after)
        row = rows.get(fp)
        if row is None:
            raise ValueError("missing row")
        rec = overlay["records"].get(fp, {})
        key = rec.get("bangumi_id")
        title = rec.get("canonical_name") or row["name"]
        if prior is None:
            if row != after:
                raise ValueError("catalog row changed")
            job = personal.get("jobs", {}).get(str(key), {})
            if (
                job.get("stage") in ("running", "queued")
                or job.get("auto")
                or str(key) in personal.get("waiting", {})
            ):
                raise ValueError("tracked title")
            remove.add(fp)
            links = [row["quark"], *row.get("kdocs_alternates", [])]
            label = "撤回片单条目"
        else:
            if h.fp(prior) != fp:
                raise ValueError("unexpected changed identity")
            links = [
                u
                for u in after.get("kdocs_alternates", [])
                if u not in prior.get("kdocs_alternates", [])
            ]
            if not links or not set(links).issubset(row.get("kdocs_alternates", [])):
                raise ValueError("alternate updated")
            row["kdocs_alternates"] = [u for u in row["kdocs_alternates"] if u not in links]
            if not row["kdocs_alternates"] and "kdocs_alternates" not in prior:
                del row["kdocs_alternates"]
            label = "撤回备用片源"
        for u in links:
            changes["undo"].append(dict(id=key, title=h.safe(title), note=label, ref=h.ref(u)[:8]))
    if len(remove) != sum(1 for prior, _ in delta if prior is None):
        raise ValueError("incomplete rollback")
    return [v for fp, v in rows.items() if fp not in remove], remove, changes

"""Export the public fields of the local metadata overlay to the LAN bookshelf."""

from pathlib import Path
import datetime, os, re, sys, json, sqlite3, hashlib, fcntl, time, collections, threading, concurrent.futures, requests, gzip, urllib.parse
from html import unescape
from settings import DATA as ROOT, STORE

META = ROOT / "anime-meta"
PUB = STORE / "site"
PR = STORE / "private"
import duckdb, shelf_index

featured = [
    400602,
    460306,
    328609,
    395378,
    183878,
    160209,
    218708,
    404804,
    515759,
    486347,
    441795,
    571784,
]


def read(p):
    return json.loads(p.read_bytes())


def put(p, raw):
    t = p.with_suffix(p.suffix + ".new")
    t.write_bytes(raw)
    t.chmod(0o644 if PUB in p.parents else 0o600)
    os.replace(t, p)


def text(s, n=1200):
    s = re.sub(r"<[^>]{0,100}>", "", str(s or ""))
    s = re.sub(r"https?://\S+", "", s)
    return re.sub(r"\s+", " ", unescape(s)).strip()[:n]


def compact(x):
    return json.dumps(x, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c").encode()


def allowed(url):
    u = urllib.parse.urlsplit(url)
    return (
        u.scheme == "https"
        and u.netloc in ("s4.anilist.co", "s.anilist.co", "image.tmdb.org")
        and u.path.endswith((".jpg", ".jpeg", ".png", ".webp"))
    )


def fetch_info(ids):
    c = duckdb.connect(
        str(META / "week.duckdb"),
        read_only=True,
        config={
            "enable_external_access": False,
            "threads": 1,
            "allow_unsigned_extensions": False,
            "memory_limit": "300MB",
        },
    )
    r = c.execute("select id,payload from public.anilist_catalog")
    wanted = (
        "title",
        "coverImage",
        "bannerImage",
        "isAdult",
        "format",
        "duration",
        "episodes",
        "mainStudios",
        "season",
        "status",
        "description",
    )
    d = {}
    while rows := r.fetchmany(128):
        for code, blob in rows:
            if int(code) in ids:
                j = json.loads(blob)
                d[int(code)] = {k: j.get(k) for k in wanted}
    c.close()
    return d


def index(raw=None):
    raw = raw or read(ROOT / "anime_metadata_v4.json")
    catalog = read(ROOT / "anime_catalog_enriched.json")
    sel = read(META / "selected.json")
    entries = {}
    aliases = collections.defaultdict(list)
    for e in catalog:
        key = hashlib.sha256((e["name"] + "\0" + e["quark"]).encode()).hexdigest()
        rec = raw["records"].get(key, {})
        if not rec.get("uid"):
            continue
        k = rec["bangumi_id"]
        aliases[k].append(text(e["name"], 140))
        entries[k] = rec
    if raw.get("starter"):
        raise RuntimeError("Run server/metadata/refresh.py before rebuilding the full catalog.")
    assert len(entries) == raw["metrics"]["works"] and entries
    discovery = shelf_index.overlay()
    added = set()
    for code, row in discovery.get("records", {}).items():
        if int(code) in entries or any(w.get("al_id") == row["al_id"] for w in entries.values()):
            continue
        added.add(code)
        entries[int(code)] = row
        sel[code] = discovery["selected"][code]
    al = fetch_info(set(x.get("al_id") for x in entries.values()))
    groups = {}
    items = []
    jobs = {}
    banners = {}

    def image(urls):
        urls = list(dict.fromkeys(u for u in urls if u and allowed(u)))
        if not urls:
            return ""
        name = hashlib.sha256(urls[0].encode()).hexdigest()[:24]
        jobs[name] = urls
        return name

    for k, w in entries.items():
        a = al.get(w.get("al_id"), {})
        q = sel.get(str(k), {})
        mark = w["content"]
        level = mark["level"]
        flags = mark["flags"]
        mask = mark["mask"]
        assert level in range(4) and (level < 2 or mask)
        for label, t in w["ai_tags"].items():
            groups[label] = t["group"]
        cover = a.get("coverImage") or {}
        pic = image(
            [
                cover.get("large"),
                (w.get("poster") or "").replace("/w500/", "/w342/"),
                cover.get("extraLarge"),
            ]
        )
        if k in featured and a.get("bannerImage") and not mask:
            banners[k] = image([a["bannerImage"]])
        title = text(w["canonical_name"])
        studios = [
            text(i.get("name"), 70)
            for i in (a.get("mainStudios") or {}).get("nodes", [])
            if i.get("name")
        ]
        allnames = [
            s
            for s in dict.fromkeys(aliases[k] + [text((a.get("title") or {}).get("romaji"))])
            if s and s != title
        ]
        tags = {t: [v["conf"], v["evidence"]] for t, v in w.get("ai_tags", {}).items()}
        intro = text(q.get("summary"), 950)
        source = "Bangumi"
        if not intro or re.search("[ぁ-ゟ]", intro):
            if w.get("tmdb_id") and w["media_type"] in ("tv", "movie"):
                f = META / "cache" / (w["media_type"] + "_" + str(int(w["tmdb_id"])) + ".json")
                overview = text(read(f).get("summary")) if f.is_file() else ""
                if (
                    len(overview) > 12
                    and re.search("[一-龥]", overview)
                    and not re.search("[ぁ-ゟ]", overview)
                ):
                    intro = overview
                    source = "TMDB · 全剧简介" if w["media_type"] == "tv" else "TMDB"
            if not intro:
                intro = text(a.get("description"), 950)
                source = "AniList"
        ratings = []
        for p in ("anilist", "mal", "bangumi", "tmdb"):
            v = w["ratings"].get(p, {})
            ratings.append([v.get("score"), v.get("n"), v.get("date"), v.get("scope")])
        items.append(
            dict(
                id=k,
                n=title,
                j=text(w.get("original_name")),
                alt=allnames,
                year=w["year"],
                date=w["date"],
                g=w["al_genres"],
                s=w["combined"],
                c=w["reliability"],
                t=tags,
                ids=[w["al_id"], w["mal_id"], w["bangumi_id"], w["tmdb_route"]],
                r=ratings,
                read=w["ai_inputs"],
                conf=w["match_confidence"],
                poster=pic,
                intro=intro,
                source=source,
                cast=[[text(n, 90), text(s, 320)] for n, s in q.get("chars", [])],
                fmt=a.get("format") or (q.get("fmt") or "").upper(),
                ep=a.get("episodes"),
                dur=a.get("duration"),
                studio=studios,
                st=a.get("status"),
                lvl=level,
                flags=flags,
                mask=mask,
                wt=mark["welfare"],
                disputed=mark["disputed"],
            )
        )
    assert items
    d = shelf_index.public(
        dict(
            time=raw["created"],
            tagGroups=groups,
            items=items,
            hero=banners,
            metrics=raw["metrics"],
            pending=[text(h.get("name"), 140) for h in raw.get("hold", [])],
        ),
        discovery,
        sel,
        added,
    )
    return d, jobs


local = threading.local()


def cache(job):
    name, urls = job
    p = PUB / "p" / name
    if p.exists() and p.stat().st_size > 500:
        return "hit"
    if not hasattr(local, "s"):
        local.s = requests.Session()
        local.s.headers["User-Agent"] = "PrivateAnimeShelf/1.0 (local artwork cache)"
    for url in urls:
        try:
            with local.s.get(url, timeout=(4, 9), stream=True, allow_redirects=False) as res:
                if res.status_code == 429:
                    time.sleep(8)
                    continue
                if res.status_code != 200 or not res.headers.get("content-type", "").lower().startswith(
                    "image/"
                ):
                    continue
                raw = res.raw.read(4500000, decode_content=True)
                if not 500 < len(raw) < 4500000 or not raw.startswith(
                    (b"\xff\xd8\xff", b"\x89PNG", b"RIFF")
                ):
                    continue
                put(p, raw)
                time.sleep(0.38)
                return "new"
        except requests.RequestException:
            continue
        except Exception:
            continue
    return "miss"


def run():
    os.umask(0o077)
    lock = open(PR / "build.lock", "a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    d, jobs = index()
    import shelf_audit

    jobs.update(shelf_audit.load().get("images", {}))

    def publish():
        added = {
            row["kdocs_id"]: row["kdocs_added"]
            for row in read(ROOT / "anime_catalog_enriched.json")
            if row.get("kdocs_id") and row.get("kdocs_added")
        }
        for item in d["items"]:
            if item["id"] in added:
                item["kdocsAdded"] = added[item["id"]]
        buf = b"window.SHELF=" + compact(d) + b";"
        put(PUB / "catalog.js.gz", gzip.compress(buf, compresslevel=5, mtime=0))
        put(PUB / "catalog.js", buf)

    put(PR / "sources.json", compact(jobs))
    if not (PUB / "catalog.js").exists():
        publish()
    order = [k for k in d["hero"].values() if k] + [
        x["poster"]
        for x in sorted(d["items"], key=lambda x: (int(x["id"] in featured), x["s"] or 0), reverse=True)
        if x["poster"]
    ]
    order = list(dict.fromkeys(order + list(jobs)))
    print(
        datetime.datetime.now(),
        "titles",
        len(d["items"]),
        "covers",
        len(order),
        "hero",
        d["hero"],
        flush=True,
    )
    counts = collections.Counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        for i, r in enumerate(pool.map(cache, [(k, jobs[k]) for k in order])):
            counts[r] += 1
            if i % 200 == 19:
                print(i + 1, counts, flush=True)
    d["hero"] = {k: v for k, v in d["hero"].items() if (PUB / "p" / v).is_file() and v}
    publish()
    print(
        datetime.datetime.now(),
        counts,
        "available",
        sum(bool(x["poster"]) and (PUB / "p" / x["poster"]).is_file() for x in d["items"]),
        flush=True,
    )


if __name__ == "__main__":
    run()

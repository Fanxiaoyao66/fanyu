"""Compile non-spoiler tag scores, independent category votes and origin flags from local full snapshots."""

from sources import *
import zipfile, sqlite3, hashlib, unicodedata


def normal(s):
    return unicodedata.normalize("NFKC", str(s)).strip().casefold()


def collect(selected):
    inputs = ["week.duckdb", "mal.db", "bgm.zip", "recent.json"]
    sig = hashlib.sha256(
        str(
            (
                "tags.3",
                [(os.stat(p).st_size, os.stat(p).st_mtime_ns) for p in inputs],
                sorted((k, x.get("al"), x.get("mal")) for k, x in selected.items()),
            )
        ).encode()
    ).hexdigest()
    from settings import PR

    file = PR / "series_tags.json"
    if file.is_file():
        cache = read(file)
        if cache.get("sig") == sig:
            return cache["works"]

    import duckdb

    aldb = duckdb.connect(
        "week.duckdb",
        read_only=True,
        config={
            "enable_external_access": False,
            "threads": 1,
            "allow_unsigned_extensions": False,
            "memory_limit": "300MB",
        },
    )
    recent = read("recent.json")
    ids = {int(x.get("al") or 0) for x in selected.values()}
    al = {}
    cur = aldb.execute("select id,payload from public.anilist_catalog")
    while batch := cur.fetchmany(128):
        for code, raw in batch:
            if int(code) not in ids:
                continue
            a = json.loads(raw)
            al[int(code)] = dict(
                ranks={
                    v["name"]: int(v.get("rank") or 0)
                    for v in a.get("tags", [])
                    if not v.get("isMediaSpoiler")
                },
                adult=bool(a.get("isAdult")),
                ag=a.get("genres", []),
                format=a.get("format"),
                source=a.get("source"),
                minutes=a.get("duration"),
            )
    aldb.close()
    maldb = sqlite3.connect("file:mal.db?mode=ro&immutable=1", uri=True)
    maldb.execute("pragma trusted_schema=off")
    mal = {
        int(k): (set((g or "").split("|")) - {""}, set((a or "").split("|")) - {""})
        for k, g, a in maldb.execute("select mal_id,genres_csv,tags_csv from anime_catalog")
    }
    maldb.close()
    bg = {}
    with zipfile.ZipFile("bgm.zip") as z:
        for line in z.open("subject.jsonlines"):
            if not b'"type":2,' in line[:100] and not b'"type": 2,' in line[:100]:
                continue
            v = json.loads(line)
            k = str(v["id"])
            if k not in selected:
                continue
            tags = {}
            for tag in v.get("tags", []):
                name = normal(tag["name"])
                tags[name] = max(tags.get(name, 0), int(tag.get("count") or 0))
            bg[k] = dict(
                bg=tags, meta=[normal(x) for x in v.get("meta_tags") or []], nsfw=bool(v.get("nsfw"))
            )
    works = {}
    for k, x in selected.items():
        ak = int(x.get("al") or 0)
        mk = int(x.get("mal") or 0)
        ma, misc = mal.get(mk, (set(), set()))
        a = al.get(ak) or dict(
            ranks={},
            ag=recent.get(str(ak), {}).get("genres", []),
            adult=False,
            format=None,
            source=None,
            minutes=None,
        )
        works[k] = dict(
            **a, mg=sorted(ma), other=sorted(misc), **bg.get(k, dict(bg={}, nsfw=False, meta=[]))
        )
    save(file, dict(sig=sig, works=works))
    return works


if __name__ == "__main__":
    w = collect(read("selected.json"))
    print(
        "platforms",
        len(w),
        {
            k: sum(bool(v.get(k)) for v in w.values())
            for k in ["ag", "mg", "bg", "ranks", "nsfw", "adult"]
        },
    )

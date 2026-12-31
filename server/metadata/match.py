"""Resolve catalog identities conservatively. Platform season routes are not interchangeable."""

from sources import *
from collections import defaultdict, Counter
import sqlite3, unicodedata, functools, hashlib
from rapidfuzz import fuzz, process
from opencc import OpenCC

zh = OpenCC("t2s")
numlist = "零一二三四五六七八九十"


def number(m):
    x = next(x for x in m.groups() if x)
    return str(numlist.index(x)) if x in numlist and len(x) == 1 else x


SEAS = re.compile(
    r"第\s*([一二三四五六七八九十\d]+)\s*[期季部]|(?:season|s)\s*(\d{1,2})(?!\d)|(\d+)(?:st|nd|rd|th)\s*season",
    re.I,
)
PART = re.compile(r"part[. ]*(\d+)", re.I)


def season(s):
    m = SEAS.search(s)
    if m and number(m).isdigit():
        return int(number(m))
    return 0


@functools.lru_cache(None)
def norm(t):
    if not t:
        return ""
    s = unicodedata.normalize("NFKC", t).casefold()
    s = re.sub(r"\(\d{4}\)\s*$", "", s)
    s = SEAS.sub(lambda m: "s" + number(m), s)
    s = re.sub(r"[\W_]+", "", s)
    if re.search("[一-龥]", s):
        s = zh.convert(s)
    return s.replace("与", "和").replace("的", "").replace("之", "")


def base(s):
    return norm(PART.sub("", SEAS.sub("", s or "")))


def season_of(q):
    return (
        season(q["cn"])
        or season(q["jp"])
        or season(q.get("title", ""))
        or (
            (
                re.search(r"/season/([1-9]\d*)", q.get("route", ""))
                and int(q["route"].split("/season/")[1].split("/")[0])
            )
            or 0
        )
    )


def digits(x):
    return int(x) if str(x).isdigit() and int(x) > 0 else None


def short(route):
    return "/".join(route.split("/")[:2])


def archiveindex():
    bg = {r["bg"]: r for r in read("bg.json")}
    ext = read("ext.json")
    bymal = defaultdict(list)
    fr = {}
    alt_tm = {}
    for f in read("fribb.json"):
        m = f.get("mal_id")
        if not m:
            continue
        if f.get("anilist_id"):
            fr[m] = f["anilist_id"]
        tm = f.get("themoviedb_id")
        if isinstance(tm, dict):
            for typ, v in tm.items():
                if not isinstance(v, int) or typ not in ("tv", "movie"):
                    continue
                path = typ + "/" + str(v)
                sn = (f.get("season") or {}).get("tmdb")
                if typ == "tv" and isinstance(sn, int) and sn > 1:
                    path += "/season/" + str(sn)
                alt_tm[m] = path
    for o in read("bgmdata.json")["items"]:
        z = {v["site"]: v["id"] for v in o["sites"] if v.get("id")}
        k = digits(z.get("bangumi"))
        if not k:
            continue
        if k not in bg:
            bg[k] = dict(
                bg=k,
                cn="",
                jp=o["title"],
                alias=[],
                summary="",
                chars=[],
                score=None,
                count=0,
                platform=0,
                date=o["begin"][:10],
                tags=[],
            )
        r = bg[k]
        r["alias"] += sum(o.get("titleTranslate", {}).values(), [])
        r.update(
            title=o["title"],
            mal=digits(z.get("mal")),
            al=digits(z.get("aniList")),
            route=z.get("tmdb", ""),
            fmt=o["type"],
        )
    maldb = sqlite3.connect("file:mal.db?mode=ro&immutable=1", uri=True)
    maldb.execute("pragma trusted_schema=off")
    ma = {i: (a, n) for i, a, n in maldb.execute("select mal_id,anilist_id,title from anime_catalog")}
    # These two former crosswalks point at an unrelated movie and a placeholder.
    for bg_id, (al_id, mal_id) in {584833: (198720, 62987), 504950: (179706, 59369)}.items():
        if bg_id in bg:
            bg[bg_id].update(al=al_id, mal=mal_id)
    for k, r in bg.items():
        m = r.get("mal") or digits(ext.get(str(k)))
        r["mal"] = m
        if m:
            r["al"] = r.get("al") or fr.get(m) or ma.get(m, (None, None))[0]
            if not r.get("route") and m in alt_tm:
                r["route"] = alt_tm[m]
            if m in ma:
                r["alias"].append(ma[m][1])
            bymal[m].append(k)
        r.setdefault("route", "")
        r["sn"] = season_of(r)
    return bg


def candidates(db, bg):
    exact = defaultdict(set)
    root = defaultdict(set)
    tm = defaultdict(set)
    al = defaultdict(set)
    for k, b in bg.items():
        ts = [b["cn"], b["jp"], b.get("title", "")] + b["alias"]
        b["names"] = {norm(t) for t in ts if isinstance(t, str) and t.strip()} - {""}
        b["roots"] = {base(t) for t in ts if isinstance(t, str) and t.strip()} - {""}
        for n in b["names"]:
            exact[n].add(k)
        for n in b["roots"]:
            root[n].add(k)
        if b["route"]:
            tm[short(b["route"])].add(k)
        if b.get("al"):
            al[b["al"]].add(k)
    fixes = read("fixes.json") if Path("fixes.json").exists() else {}
    result = []
    for i, e in enumerate(db):
        title = e["name"]
        q = season(title)
        ts = list(
            dict.fromkeys(
                [title] + re.split("[／/|]", title) + re.split(r" +(?=[a-zA-Z一-龥])", title, 1)
            )
        )
        ns = {norm(t) for t in ts if t == title or len(norm(t)) >= 2} - {""}
        roots = {base(t) for t in ts if t == title or len(base(t)) >= 2} - {""}
        jp = norm(e.get("original_name"))
        year = str(e.get("year") or "")
        route = str(e.get("media_type")) + "/" + str(e.get("tmdb_id"))
        known_al = digits(e.get("al_id"))
        opts = tm[route] | exact[jp] | al[known_al]
        for n in ns:
            opts |= exact[n]
        for n in roots:
            opts |= root[n]
        if title in fixes:
            forced = fixes[title]
            if forced is None:
                result.append(dict(name=title, why="manual-hold", conf=0))
                continue
            assert forced in bg, (title, forced)
            opts.add(forced)

        def score(k):
            b = bg[k]
            sn = b["sn"]
            rid = short(b["route"])
            signals = []
            hit = ns & b["names"]
            bhit = roots & b["roots"]
            same = route == rid and bool(b["route"])
            orig = jp and jp in b["names"]
            dateok = bool(year and b["date"][:4] == year)
            movie = bool(re.search("剧场版|劇場版|电影", title))
            sim = max(
                (fuzz.ratio(x, y) for x in roots for y in b["roots"] if min(len(x), len(y)) >= 3),
                default=0,
            )
            s = 0
            if title in fixes and k == fixes[title]:
                return 500, ["reviewed"]
            if hit:
                full = norm(title) in hit
                s += 86 if full else 76
                if norm(b["cn"]) in hit:
                    s += 6
                if max(map(len, hit)) <= 2 and not (same or orig or dateok):
                    s -= 24
                signals.append("title")
            elif bhit:
                s += 45
                signals.append("base")
            elif sim >= 67:
                s += min(44, (sim - 60) * 1.37)
                signals.append("near")
            if orig:
                s += 44
                signals.append("original")
            if same:
                s += 46
                signals.append("tmdb")
            if known_al and b.get("al") == known_al:
                s += 18
                signals.append("catalog_al")
            if dateok:
                s += 9
                signals.append("year")
            if b.get("mal") and b.get("al"):
                s += 3
            if q:
                if sn == q:
                    s += 35
                    signals.append("season")
                elif sn or q > 1:
                    return -90, ["season conflict"]
            elif sn > 1 and not hit:
                s -= 68
            if movie and (b.get("fmt") == "movie" or rid.startswith("movie/")):
                s += 10
            if not movie and ("剧场版" in b["cn"] or "劇場版" in b["jp"]) and not hit and not same:
                s -= 28
            if not hit and not bhit and not same and not orig:
                return -100, []
            if not hit and not bhit and not same and sim < 68 and not dateok:
                s -= 20
            if ("part" in title.casefold()) != (
                "part" in (b["cn"] + b["jp"] + b.get("title", "")).casefold()
            ) and not hit:
                s -= 19
            if (
                not hit
                and not bhit
                and sim < 50
                and orig
                and same
                and not (set(e.get("genres") or []) & {"动画"})
            ):
                s -= 75
            if (
                hit
                and not q
                and not sn
                and norm(title) == norm(b["cn"])
                and title not in ("死神", "怪物")
            ):
                s += 9
            return round(s, 1), signals

        results = sorted([(score(k), k) for k in opts], reverse=True)
        if not results:
            results = [((0, []), None)]
        (best, why), winner = results[0]
        margin = best - (results[1][0][0] if len(results) > 1 else 0)
        if best == 500 or (best >= 82 and margin >= 12):
            conf = (
                0.995
                if best == 500
                else round(min(0.99, 0.83 + max(0, best - 82) / 380 + min(70, margin) / 1200), 3)
            )
        else:
            conf = 0
        entry = dict(
            name=title,
            bg=winner if conf else None,
            conf=conf,
            why=why,
            points=best,
            gap=round(margin, 2),
            options=[[k, s] for (s, w), k in results[:3] if k],
        )
        result.append(entry)
    return result


if __name__ == "__main__":
    bg = archiveindex()
    rows = candidates(catalog(), bg)
    save("match.json", rows)
    selected = {
        str(r["bg"]): {k: v for k, v in bg[r["bg"]].items() if k not in ["names", "roots", "alias"]}
        for r in rows
        if r.get("bg")
    }
    for r, e in zip(rows, catalog()):
        if not r.get("bg"):
            continue
        q = selected[str(r["bg"])]
        if not q["route"] and e.get("tmdb_id"):
            typ = e.get("media_type") or ("tv" if q["bg"] in [282031, 455912] else None)
            if typ not in ("tv", "movie"):
                continue
            route = typ + "/" + str(e["tmdb_id"])
            cached = CACHE / (route.replace("/", "_") + ".json")
            if cached.exists():
                x = read(cached)
                if 16 in x["genres"] and (
                    norm(x.get("original_title") or x.get("original_name")) == norm(q["jp"])
                    or norm(q["cn"]) == norm(x.get("name") or x.get("title"))
                    or q["bg"] in [544020, 524894, 616383, 426983, 243430, 505562]
                ):
                    q["route"] = route + (
                        "/season/" + str(q["sn"]) if typ == "tv" and q["sn"] > 1 else ""
                    )
                    q["tm_verified"] = True
    # Independently checked title matches for missing links. Do not map an ONA split to the wrong season.
    for k, vals in {
        600890: (201151, None),
        559080: (None, None),
        247182: (101705, 37914),
        544020: (187921, 61200),
        48032: (15391, 15391),
        66375: (17157, 17157),
        38137: (7265, 7265),
        7783: (8577, 8577),
        486676: (None, 59274),
        4023: (111, 111),
        274357: (107908, 39249),
        13343: (10294, 10294),
    }.items():
        if str(k) in selected:
            selected[str(k)].update(al=vals[0], mal=vals[1])
    for k, v in {
        600890: "tv/304577",
        559080: "tv/204084",
        247182: "tv/138190",
        75533: "tv/338185",
        38137: "tv/325655",
        348598: "movie/712454",
    }.items():
        if str(k) in selected:
            selected[str(k)]["route"] = v
    save("selected.json", selected)
    print(
        len(rows),
        len(selected),
        Counter(
            "".join(str(int(bool(b.get(f)))) for f in ("bg", "mal", "al", "route"))
            for b in selected.values()
        ),
        "hold",
        sum(not e.get("bg") for e in rows),
    )

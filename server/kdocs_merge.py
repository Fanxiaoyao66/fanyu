"""Incremental KDocs catalog update. No transfer, cloud writes or user-state writes."""

import collections, datetime, hashlib, re, time, unicodedata
from shelf_history import ZONE, ref

URL = "https://www.kdocs.cn/l/cnOBXUamMBJJ"
SHARE = re.compile(r"https://pan\.quark\.cn/s/[A-Za-z0-9]{12}/?")


def require(flag, reason):
    if not flag:
        raise ValueError(reason)


def norm(name):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", name)).casefold()


def validate(d, prev=None):
    require(
        d.get("url") == URL and "日漫番剧分享" in d.get("title", "") and d.get("complete") is True,
        "unexpected KDocs document",
    )
    require(-300 < time.time() - int(d["time"]) < 86400, "old document")
    headers = set(d["headings"])
    require(
        {"A", "Z"} <= headers and len(headers) >= 45 and sum("月番剧" in h for h in headers) >= 16,
        "missing sections",
    )
    pairs = {}
    require(2300 <= len(d["rows"]) <= 10000, "unexpected table size")
    for n, u in d["rows"]:
        require(
            isinstance(n, str)
            and 1 <= len(n.strip()) <= 180
            and not re.search(r"[\x00-\x1f\x7f<>]|https?://|\u202e", n, re.I),
            "unexpected title",
        )
        require(SHARE.fullmatch(u), "unexpected share URL")
        n = " ".join(n.split())
        pairs.setdefault((norm(n), u.rstrip("/")), n)
    current = {n for n, u in pairs}
    require(len(current) >= 2250 and len({u for n, u in pairs}) >= 2200, "partial catalog")
    if prev:
        old = {norm(n) for n, u in prev["rows"]}
        require(
            len(old & current) >= 0.94 * len(old) and len(current) <= len(old) * 1.18,
            "unexpected source change",
        )
        require(len(pairs) >= 0.95 * len(prev["rows"]), "incomplete read")
    return [(v, u) for (_, u), v in pairs.items()]


def root(u):
    return u.split("#", 1)[0].rstrip("/")


def fingerprint(e):
    return hashlib.sha256((e["name"] + "\0" + e["quark"]).encode()).hexdigest()


def merge(raw, records, rows, resolve, ignored):
    by_title = collections.defaultdict(list)
    by_id = collections.defaultdict(list)
    seen = set()
    for i, r in enumerate(raw):
        by_title[norm(r["name"])].append(i)
        for u in [r["quark"], *r.get("kdocs_alternates", []), *r.get("quark_alternates", [])]:
            seen.add(root(u))
            seen.add(u.rstrip("/"))
        k = records.get(fingerprint(r), {}).get("bangumi_id")
        if k:
            by_id[k].append(i)
    grouped = collections.defaultdict(dict)
    for name, url in rows:
        grouped[url].setdefault(norm(name), name)
    same = len(seen & set(grouped))
    require(same >= min(len(grouped), len(raw)) * 0.55, "source overlap too small")
    changes = {"added": [], "alternates": [], "review": []}
    todo = []

    def hold(url, names, reason):
        changes["review"].append(dict(names=names, url=url, reason=reason))

    def alternate(i, u):
        r = raw[i]
        if u not in r.setdefault("kdocs_alternates", []):
            r["kdocs_alternates"].append(u)
            changes["alternates"].append([r["name"], u])

    for u, ns in grouped.items():
        if u in seen:
            continue
        names = list(ns.values())
        if ref(u) in ignored:
            hold(u, names, "previously rejected")
            continue
        if len(ns) > 1:
            hold(u, names, "shared folder, confirm subdirectories")
            continue
        n = names[0]
        idx = by_title.get(norm(n), [])
        # A legacy row may say "film" even though its published ID is a TV series.
        is_film = bool(re.search("剧场版|劇場版|电影|電影|剧场编集版", n))
        if is_film:
            idx = [
                i for i in idx if records.get(fingerprint(raw[i]), {}).get("media_type") == "movie"
            ]
        if len(idx) > 1:
            hold(u, names, "ambiguous catalog title")
        elif idx:
            if records.get(fingerprint(raw[idx[0]]), {}).get("uid"):
                alternate(idx[0], u)
            else:
                hold(u, names, "existing title not mapped")
        else:
            todo.append((n, u))
    if todo:
        index = resolve()
        bg = index.works
        for n, u in todo:
            k = index.find(n)
            if not k:
                hold(u, [n], "uncertain title or season")
                continue
            if re.search("剧场版|劇場版|电影|電影|剧场编集版", n) and not (
                bg[k].get("route") or ""
            ).startswith("movie/"):
                hold(u, [n], "movie and TV conflict")
                continue
            if k in by_id:
                if len(by_id[k]) != 1:
                    hold(u, [n], "multiple source records")
                else:
                    alternate(by_id[k][0], u)
                continue
            q = bg[k]
            route = q.get("route") or ""
            route_id = re.fullmatch(r"(tv|movie)/(\d+)(?:/season/\d+(?:/episode/\d+)?)?", route)
            if not route_id or not q.get("al") or not q.get("jp"):
                hold(u, [n], "incomplete cross-platform identity")
                continue
            entry = dict(
                name=n,
                quark=u,
                matched=True,
                catalog_source=URL,
                catalog_added_on=datetime.datetime.now(ZONE).date().isoformat(),
                kdocs_added=int(time.time()),
                kdocs_id=k,
                kdocs_route=route,
                kdocs_begin=q["date"],
                kdocs_type=q["fmt"],
                kdocs_mal=q.get("mal"),
                original_name=q["jp"],
                year=q["date"][:4],
                media_type=route_id[1],
                tmdb_id=int(route_id[2]),
                al_id=q["al"],
                genres=["动画"],
            )
            by_id[k].append(len(raw))
            raw.append(entry)
            changes["added"].append([n, u, k])
    require(len(changes["added"]) <= 150 and len(changes["alternates"]) <= 1000, "batch too large")
    return changes


# Match complete titles and aliases, keeping season, part and film distinctions.
SEASON = re.compile(
    r"第\s*([一二三四五六七八九十\d]+)\s*[期季部]|(?:season|s)\s*0*(\d{1,2})(?!\d)|(\d+)(?:st|nd|rd|th)\s*season",
    re.I,
)


def normal_title(s):
    def number(m):
        x = next(v for v in m.groups() if v)
        digits = "零一二三四五六七八九十"
        return "s" + (str(digits.index(x)) if len(x) == 1 and x in digits else x)

    s = re.sub(r"\(\d{4}\)\s*$", "", unicodedata.normalize("NFKC", s).casefold())
    return re.sub(r"[\W_]+", "", SEASON.sub(number, s))


class TitleIndex:
    def __init__(self, data):
        self.works = {}
        self.names = collections.defaultdict(set)
        for item in data["items"]:
            ids = {s["site"]: str(s.get("id", "")) for s in item["sites"]}

            def number(key):
                t = ids.get(key, "")
                return int(t) if re.fullmatch("[1-9][0-9]{0,10}", t) else None

            k = number("bangumi")
            if not k:
                continue
            title = item["title"]
            fmt = item["type"].upper()
            if not title or len(title) > 350 or re.search(r"[<>\x00-\x1f]|https?://", title, re.I):
                continue
            date = (item.get("begin") or "")[:10]
            if not re.fullmatch(r"\d{4}-\d\d-\d\d", date):
                continue
            self.works[k] = dict(
                jp=title,
                date=date,
                al=number("aniList"),
                mal=number("mal"),
                route=ids.get("tmdb", ""),
                fmt=fmt,
            )
            for v in [title] + [
                n for names in item.get("titleTranslate", {}).values() for n in names
            ]:
                key = normal_title(v)
                if key:
                    self.names[key].add(k)

    def find(self, name):
        found = self.names.get(normal_title(name), set())
        if len(found) != 1:
            return None
        k = next(iter(found))
        q = self.works[k]
        year = re.search(r"\((\d{4})\)\s*$", unicodedata.normalize("NFKC", name))
        if year and not q["date"].startswith(year[1]):
            return None
        if q["fmt"] == "MOVIE" and not q["route"].startswith("movie/"):
            return None
        return k

"""Conservative second pass for unclaimed files in completed series inventories."""

import re
from html import unescape
import unicodedata
from collections import Counter, defaultdict
from functools import lru_cache

import shelf_companions as extras


_TV = re.compile(r"(tv/[1-9]\d*)(?:/season/[1-9]\d*(?:/episode/[1-9]\d*)?)?$")
_FILM = re.compile(r"movie/[1-9]\d*$")
_YEAR = re.compile(r"(?<!\d)((?:19|20)\d\d)(?!\d|[pPxX])")
_PART = re.compile(
    r"(?i)s0*[1-9]\d*e\d+|第\s*\d+\s*[集话話]|(?:^|[^a-z])ep(?:isode)?[ ._-]*\d+"
    r"|(?:ova|oad|sp|special)[ ._-]*0*(?:[2-9]|[1-9]\d{1,2})(?!\d)|合集|全集|总集篇|總集篇"
    r"|(?:^|[^a-z])(?:pv|cm|ncop|nced|trailer|menu)\d*"
)
_GROUP = re.compile(r"^\s*[\[【]([^\]】]{1,65})[\]】]\s*")
_FORMAT = re.compile(
    r"(?i)剧场版|劇場版|映画|电影版?|電影版?|特别篇|特別篇|"
    r"(?<![a-z])(?:(?:the[\W_]+)?movie|gekij(?:ou?|oo|ō|ô)[ ._-]*ban|eiga|ova|oad|oav|special|sp)(?![a-z])"
)
_TECH = re.compile(
    r"(?i)(?<![a-z0-9])(?:bd(?:rip)?|web[-_. ]?(?:dl|rip)|blu[-_. ]?ray|remux|"
    r"\d{3,4}x\d{3,4}[pi]?|(?:480|576|720|1080|2160)[pi]?|4k|uhd|[xh][.-]?26[45]|"
    r"(?:hi|ma)10p?|yuv(?:420|444)p10(?:le)?|23\.976fps|[2-9]audio|"
    r"hevc|avc|flac(?:x\d)?|aac|ac3|dts|hdr|(?:8|10)bit|chs|cht|jpn|jpsc|jp|gb|big5|[0-9a-f]{8})(?![a-z0-9])"
    r"|(?:简繁|繁简|简体|繁体|简日|繁日|双语|中字|内嵌|内封|外挂|日语|国语)+"
)


def _titles(q):
    return [q.get("cn"), q.get("jp"), q.get("title"), *(q.get("alias") or [])]


def _strong(s):
    return len(s) >= (3 if re.search("[一-龥ぁ-ヿ]", s) else 6)


def _file_words(name):
    """Drop only recognized release tags. Never trim a trailing sequel number."""
    s = unicodedata.normalize("NFKC", unescape(name.rsplit(".", 1)[0]))
    s = _TECH.sub(" ", extras.S00.sub(" ", s))
    prefix = _GROUP.match(s)
    if prefix and re.search(r"(?i)字幕|制作|製作|sub[s]?|^[a-z][a-z0-9&_. -]{1,26}$", prefix[1]):
        yield s[prefix.end() :]
    yield s


def attach(pending, pools, selected, bg, films, graph, found, meta, M, S):
    """Add only new identities with exact evidence. No remote queries or pending edits."""
    roots = defaultdict(list)
    by_al = defaultdict(list)
    for k, q in bg.items():
        aid = q.get("al")
        if aid in films:
            by_al[aid].append((str(k), q))
        elif aid and (m := _TV.fullmatch(q.get("route") or "")):
            if (q.get("fmt") or "").lower() in ("tv", "web", "ona", "tv_short"):
                roots[m[1]].append(q)
    parents = {}
    for q in selected.values():
        m = _TV.fullmatch(q.get("route") or "")
        if not m or not q.get("al") or q["al"] in films:
            continue
        root = m[1]
        roots[root].append(q)
        if root not in parents or q["route"] == root:
            parents[root] = q
    related = defaultdict(set)
    for aid, f in films.items():
        for parent in f["links"]:
            related[parent].add(aid)
    used = {fp for r in found.values() for z in r.get("refs", {}).values() for fp in z["files"]}
    prior = [*selected.values(), *meta.values()]
    occupied = {q.get("route") for q in prior} | {r.get("route") for r in found.values()}
    known_al = {q.get("al") for q in prior}
    known_mal = {q.get("mal") for q in prior}
    specials = extras.Specials(S, limit=0)

    @lru_cache(32768)
    def clean(s):
        return M.norm(_FORMAT.sub(" ", unicodedata.normalize("NFKC", s)))

    @lru_cache(None)
    def cached(route):
        path = S.CACHE / (route.replace("/", "_") + ".json")
        return S.read(path) if path.exists() else {}

    @lru_cache(None)
    def options(root):
        base = {clean(v) for q in roots[root] for v in _titles(q) if v}
        base = {v for v in base if _strong(v)}
        related_ids = set()
        for q in roots[root]:
            related_ids.update(graph.get(q["al"], ()))
            related_ids.update(related[q["al"]])
        # Restrict the additional hop to a film's own movie sequel/prequel chain.
        indirect = set()
        for aid in related_ids:
            if films.get(aid, {}).get("fmt") == "MOVIE":
                indirect.update(
                    other
                    for other in films[aid]["links"]
                    if films.get(other, {}).get("fmt") == "MOVIE"
                )
        indirect.difference_update(related_ids)
        results = []
        for aid in sorted(related_ids | indirect):
            if aid not in films or len(by_al[aid]) != 1:
                continue
            k, q = by_al[aid][0]
            f = films[aid]
            if (
                not f["mal"]
                or q.get("mal") != f["mal"]
                or (q.get("date") or "")[:4] != f["date"][:4]
            ):
                continue
            route = q.get("route") or ""
            movie = bool(_FILM.fullmatch(route))
            episode = extras.ROUTE.fullmatch(route)
            if movie:
                entry = cached(route)
                if entry.get("id") and str(entry["id"]) != route.split("/")[1]:
                    continue
                if entry.get("genres") and 16 not in entry["genres"]:
                    continue
                if entry.get("release_date") and entry["release_date"][:4] != f["date"][:4]:
                    continue
            else:
                if f["fmt"] == "MOVIE":
                    continue
                if episode and "tv/" + episode[1] == root:
                    number = int(episode[2])
                    rows = cached("specials_" + episode[1]).get("episodes", [])
                    dates = [d for n, d, *_ in rows if n == number]
                    if rows and (len(dates) != 1 or dates[0] and dates[0] != f["date"]):
                        continue
                elif route in ("", root, root + "/season/0"):
                    hit = specials.episode(root.split("/")[1], f)
                    if not hit:
                        continue
                    number = hit[0]
                else:
                    continue
                if not 1 <= number <= 3000:
                    continue
                route = root + "/season/0/episode/" + str(number)
            values = _titles(q) + f["titles"]
            if movie:
                values.extend([entry.get("title"), entry.get("original_title")])
            aliases = {clean(v.split("|")[-1]) for v in values if v}
            aliases = {a for a in aliases if _strong(a)}
            if not aliases or f["minutes"] < 5:
                continue
            # Some releases use only the subtitle beneath a named series folder.
            # It must be distinctive on its own and must not be a season marker.
            for title in tuple(aliases - base):
                for p in base:
                    if title.startswith(p):
                        sub = title[len(p) :]
                        if len(sub) >= (
                            4 if re.search("[一-龥ぁ-ヿ]", sub) else 9
                        ) and not re.match(
                            r"part\d|season\d|s\d|第.+季|extraepisode|未播出|特别篇", sub
                        ):
                            aliases.add(sub)
            results.append((k, q, route, f, aliases))
        # A generic "OVA" may refer to a different sequel, a multi-part extra,
        # or a season without its own id. Allow it only with a dated singleton
        # S00, matching parent title and exactly one related OVA in the graph.
        only = {
            aid for aid in related_ids if aid in films and films[aid]["fmt"] in ("OVA", "SPECIAL")
        }
        singleton = None
        if len(only) == 1:
            aid = next(iter(only))
            when = films[aid]["date"]
            slot = [(d, n) for sn, d, n in cached(root).get("seasons", []) if sn == 0]
            if slot == [(when, 1)] and films[aid]["fmt"] == "OVA":
                singleton = aid
        return base, results, singleton, indirect

    hits = {}
    claims = defaultdict(set)
    for (owner, _, _reason), units in pending.items():
        parent = selected.get(owner, {})
        m = _TV.fullmatch(parent.get("route") or "")
        if not m or m[1] not in parents:
            continue
        root = m[1]
        base, choices, singleton, indirect = options(root)
        if not base or not choices:
            continue
        for code, path, typ, files in units:
            if typ not in extras.TYPES or code not in pools or pools[code][0] != owner:
                continue
            if extras.SKIP.search(path):
                continue
            tree = clean(path)
            copies = Counter((n, z) for n, z in files)
            for name, size in files:
                key = extras.fp(path, name, size)
                if (
                    key in used
                    or copies[name, size] != 1
                    or not extras.VIDEO.search(name)
                    or size < 20_000_000
                ):
                    continue
                if extras.SKIP.search(name) or _PART.search(_TECH.sub(" ", name)):
                    continue
                years = set(_YEAR.findall(name))
                if len(years) > 1:
                    continue
                terms = {clean(_YEAR.sub(" ", t)) for t in _file_words(name)}
                if not any(p in tree or any(p in t for t in terms) for p in base):
                    continue
                sn = extras.S00.search(name)
                if sn and len(extras.S00.findall(name)) != 1:
                    continue
                roman = extras.roman_file(name, typ) if typ == "MOVIE" else ""
                if (
                    roman
                    and extras.SIDE.search(path.rsplit("/", 1)[-1])
                    and not extras.SIDE.search(name)
                ):
                    roman = ""
                winners = []
                for k, q, route, f, aliases in choices:
                    movie = route.startswith("movie/")
                    if size < max(180_000_000 if movie else 0, min(f["minutes"], 120) * 1_000_000):
                        continue
                    if years and f["date"][:4] not in years:
                        continue
                    if sn and (movie or not route.endswith("/episode/" + str(int(sn[1])))):
                        continue
                    if f["fmt"] == "MOVIE" and (
                        typ != "MOVIE" or extras.OVA.search(name) or extras.SPECIAL.search(name)
                    ):
                        continue
                    if not movie and extras.MOVIE.search(name):
                        continue
                    official = bool(
                        roman
                        and movie
                        and f["fmt"] == "MOVIE"
                        and any(extras.roman_title(t, typ) == roman for t in f["titles"] if t)
                    )
                    if not official and q["al"] in indirect:
                        continue
                    matches = terms & aliases
                    if not matches:
                        # Bilingual filenames have to consist of two *complete*
                        # aliases for the same release, with no trailing part number.
                        for t in terms:
                            for a in aliases - base:
                                if t.startswith(a) and t[len(a) :] in aliases - base:
                                    matches.add(a)
                    if not official and not matches - base:
                        # A year and file size alone cannot identify an eponymous movie.
                        same_ova = (
                            not movie
                            and typ == "OVA"
                            and singleton == q["al"]
                            and route.endswith("/season/0/episode/1")
                            and extras.OVA.search(name)
                            and not extras.MOVIE.search(name)
                            and not extras.SPECIAL.search(name)
                            and not _YEAR.search(path)
                            and bool(terms & base)
                            and f["minutes"] >= 10
                        )
                        if not same_ova and not (matches and sn):
                            continue
                    winners.append((k, q, route, f, official))
                if len(winners) != 1:
                    continue
                k, q, route, f, official = winners[0]
                if official and k in found:
                    prior_record = found[k]
                    record = meta.get(k) or selected.get(k) or {}
                    if (
                        prior_record.get("verifiedExtra")
                        and prior_record.get("root") == root
                        and prior_record.get("route") == record.get("route") == route
                        and record.get("al") == q["al"]
                        and record.get("mal") == q["mal"]
                        and not prior_record.get("manualConfirmed")
                    ):
                        prior_record["refs"].setdefault(code, dict(files={}, eps=[1]))["files"][
                            key
                        ] = 1
                        used.add(key)
                    continue
                if k in found or k in meta or k in selected or route in occupied:
                    continue
                if q["al"] in known_al or q["mal"] in known_mal:
                    continue
                identity = (k, root, route)
                for token in (("work", k), ("route", route), ("mal", q["mal"]), ("file", key)):
                    claims[token].add(identity)
                slots = hits.setdefault(identity, (q, f, defaultdict(dict)))[2]
                slots[code][key] = 1

    for (k, root, route), (q, f, slots) in hits.items():
        if any(len(claims[t]) != 1 for t in (("work", k), ("route", route), ("mal", q["mal"]))):
            continue
        refs = {}
        for code, files in slots.items():
            good = {key: 1 for key in files if len(claims["file", key]) == 1}
            if good:
                refs[code] = dict(files=good, eps=[1])
        parent = parents[root]
        label = parent.get("cn") or parent.get("jp")
        if not refs or not label:
            continue
        movie = route.startswith("movie/")
        meta[k] = dict(q, route=route, sn=0)
        found[k] = dict(
            root=root,
            season=0,
            type="MOVIE" if movie else f["fmt"],
            verifiedExtra=True,
            route=route,
            parentName=label,
            refs=refs,
        )

"""Resolve single-release specials and films from public metadata and private inventory.
No transfer requests. Only publish one-to-one file evidence, never a whole mixed folder.
"""

from collections import defaultdict
from datetime import date
from functools import lru_cache
import hashlib
import re
import time
import unicodedata

LOCAL_BASE = 800_000_000  # Only used for an AniList release with no separate Bangumi subject.
TYPES = {"MOVIE", "OVA", "SPECIAL"}
MOVIE = re.compile(
    r"剧场版|劇場版|电影|電影|映画|(?<![a-z])(?:movies?|gekij(?:ou?|oo|ō|ô)[ ._-]*ban|eiga)(?![a-z])",
    re.I,
)
SIDE = re.compile(r"外[传傳伝]|(?<![a-z])(?:gaiden|side[ _.-]*story)(?![a-z])", re.I)
OVA = re.compile(
    r"(?<![a-z])(?:ova|oad|oav|extra[_. -]*episodes?|unaired(?:[_. -]*episode)?)(?![a-z])|未播出|未放[送映]",
    re.I,
)
SPECIAL = re.compile(r"特[别別]篇|番外篇?|(?<![a-z])(?:sp|specials?)(?![a-z])|s00e\d+", re.I)
SKIP = re.compile(
    r"花絮|预告|預告|予告|先行|特[報报]|访谈|訪談|真人|舞台[劇剧]|广播|廣播|特典影像|映像特典|宣传|音轨|音[声聲]|サントラ|インタビュー|ノンテロップ|上映版|解说|菜单|声优|[动動]画[册冊]|(?<![a-z])(?:menus?|ncop|nced|cm|pv|mv|op|ed|ost|sample|trailer|teaser|promo|making|promotional|bonus|creditless|interview|preview|recap|bdrip[ _-]test)(?![a-z])",
    re.I,
)
EPISODE = re.compile(
    r"第\s*\d+\s*[集话話]|(?<![a-z])(?:s[1-9]\d*e|ep(?:isode)?[ ._#-]*)\d+|[\[\s_-]\d{1,3}v?\d?[\]\s._-]",
    re.I,
)
MULTI = re.compile(r"(?:\d+\s*[-~～]\s*\d+|全集|合集|(?<![a-z])tv(?![a-z])|全\d+[话集])", re.I)
TECH = re.compile(
    r"^(?:$|bd|webrip|webdl|hdtv|bluray|dvd|remux|uhd|a[vc]c|hevc|flac|hdr|av1|x26[45]|h26[45]|ma10|v[2-9]|1080|2160|1920|3840|1280|720p|10bit|8bit|4k|2k|fullhd|chs|cht|gb|big5|baha|国语|简|繁|中字|电影|剧场版|movie(?!\d)|[0-9a-f]{8}$)"
)
S00 = re.compile(r"(?<![a-z])s00e0*(\d{1,4})(?!\d)", re.I)
ROUTE = re.compile(r"tv/([1-9]\d*)/season/0/episode/([1-9]\d*)")
VIDEO = re.compile(r"\.(?:mp4|mkv|avi|mov|m4v|ts)$", re.I)


def fp(path, name, size):
    return hashlib.sha256((path + "\0" + name + "\0" + str(size)).encode()).hexdigest()[:16]


# Match only whole Latin titles. Do not reorder subtitle words or discard part numbers.
_MACRONS = str.maketrans(
    {"ō": "ou", "ô": "ou", "ū": "uu", "û": "uu", "ā": "aa", "ī": "ii", "ē": "ee"}
)
_LONG = re.compile(r"(?<=[bcdfghjklmnpqrstvwxyz])(?:ou|oo|uu)(?![aeiou])")
_ROMAN_MARK = {
    "MOVIE": re.compile(r"\b(?:(?:the\s+)?movie|gekijo\s*ban|eiga)\b"),
    "OVA": re.compile(r"\b(?:ova|oad|oav)\b"),
    "SPECIAL": re.compile(r"\b(?:special|sp)\b"),
}
_ENCODE = re.compile(
    r"(?i)(?<![a-z0-9])(?:ma10p?|hi10p?|(?:480|576|720|1080|2160)[pi]|[xh]\.?26[45]|"
    r"(?:bd|web)(?:rip|dl)?|blu[ ._-]?ray|aac|flac(?:x\d)?|hevc|avc|10bit|"
    r"hdr10\+?|hdr|sdr|dovi(?:[ _-]*p[578](?:\.[016])?)?|uhd|4k|chs|cht|jpn|[0-9a-f]{8})(?![a-z0-9])"
)
_TEAM = re.compile(
    r"(?i)^\s*\[(?:[a-z0-9.&+ _-]{0,55}(?:studio|subs?|fansub|raws)|reinforce|moozzi2|lolihouse)\]\s*"
)
_PARTICLES = {"の": "no", "を": "wo", "と": "to", "は": "wa"}
_SEASONS = (
    "first",
    "second",
    "third",
    "fourth",
    "fifth",
    "sixth",
    "seventh",
    "eighth",
    "ninth",
    "tenth",
)
_SEASON = re.compile(
    r"\b(?:s(?:eason)?\s*(\d{1,2})|(\d{1,2})(?:st|nd|rd|th)\s*season|dai\s*(\d{1,2})\s*ki|("
    + "|".join(_SEASONS)
    + r")\s+season)\b"
)
_END_EP = re.compile(r"(?:^|[ ._\[\(-])(?:[Ee][Pp]?[ _.-]*)?(\d{1,3})(?:v[1-9])?[\] _.)-]*$")


@lru_cache(32768)
def roman_text(s):
    s = unicodedata.normalize("NFKC", s).casefold().translate(_MACRONS)
    s = re.sub(r"(?<=[a-z])\s*([のをとは])\s*(?=[a-z])", lambda m: " " + _PARTICLES[m[1]] + " ", s)
    return _LONG.sub(lambda m: m[0][0], s)


@lru_cache(32768)
def roman_title(s, typ):
    if not s or not isinstance(s, str) or len(s) > 400 or typ not in _ROMAN_MARK:
        return ""
    label = roman_text(s)
    if any(ch.isalnum() and not ch.isascii() for ch in label):
        return ""
    label = re.sub("[^a-z0-9]+", " ", label).strip()
    marker = _ROMAN_MARK[typ]
    matches = list(marker.finditer(label))
    if len(matches) != 1:
        return ""
    body = marker.sub("", label).strip()
    if any(p.search(body) for p in _ROMAN_MARK.values()):
        return ""
    return body.replace(" ", "") if len(re.findall("[a-z]", body)) >= 8 else ""


@lru_cache(32768)
def season_alias(text, expected=0):
    """Keep Japanese particles, sequel and cour numbers. Only translate explicit seasons."""
    text = roman_text(text)
    if not text.isascii():
        return ""
    text = re.sub("[^a-z0-9]+", " ", text).strip()

    def replace(m):
        n = _SEASONS.index(m[4]) + 1 if m[4] else int(m[1] or m[2] or m[3])
        return f"s{n}" if not expected or expected == n else "!"

    return _SEASON.sub(replace, text).replace(" ", "")


def roman_season(qs, direct, root, files, sn, year, infos, epnum):
    """Accept only a complete, numbered season, with a matching official title on every file."""
    if not 1 <= sn <= 99 or len(files) < 2 or not re.fullmatch(r"tv/[1-9]\d*", root):
        return None
    route = root + "/season/" + str(sn)
    subjects = [
        (k, q)
        for k, q in qs.items()
        if q.get("route") == route
        or sn == 1
        and q.get("route") == root
        and q.get("sn") in (None, 0, 1)
    ]
    if len(subjects) != 1 or any(
        (q.get("route") or "").startswith(route + "/episode/") for q in qs.values()
    ):
        return None
    key, q = subjects[0]
    info = infos.get(q.get("al"), {})
    if key not in direct or not q.get("mal") or info.get("format") not in ("TV", "TV_SHORT", "ONA"):
        return None
    if year and str(year) != (q.get("date") or "")[:4]:
        return None
    if len(files) != info.get("episodes"):
        return None
    labels = {season_alias(t, sn) for t in (info.get("title") or {}).values() if t}
    labels = {t for t in labels if "!" not in t and len(re.findall("[a-z]", t)) >= 8}
    if not labels:
        return None
    pairs = []
    for name, size in files:
        if not VIDEO.search(name) or size < 20_000_000 or classify(name) or SKIP.search(name):
            return None
        n = epnum(name)
        if not n:
            return None
        stem = _ENCODE.sub(" ", _TEAM.sub("", name.rsplit(".", 1)[0]))
        stem = re.sub(r"\[[\s_+.-]*\]", " ", stem)
        stem = re.sub(r"(?i)\bs(\d{1,2})e(?=\d)", r"s\1 E", stem)
        m = _END_EP.search(stem)
        if not m or n != int(m[1]) or re.search(r"\d+\.\d+", stem):
            return None
        word = season_alias(stem[: m.start()], sn)
        if word not in labels:
            return None
        pairs.append((n, (name, size)))
    return (key, pairs) if {n for n, _ in pairs} == set(range(1, len(files) + 1)) else None


def roman_file(name, typ):
    if not VIDEO.search(name) or S00.search(name) or SKIP.search(name):
        return ""
    if typ == "MOVIE" and (SPECIAL.search(name) or OVA.search(name)):
        return ""
    stem = unicodedata.normalize("NFKC", name.rsplit(".", 1)[0])
    stem = _TEAM.sub("", stem)
    return roman_title(_ENCODE.sub(" ", stem), typ)


def film_alias(x, name):
    """Use the same complete-title check in the live picker and in background discovery."""
    label = roman_file(name, "MOVIE")
    return bool(
        label
        and any(
            roman_title(title, "MOVIE") == label
            for title in (x.get("n"), x.get("j"), *x.get("alt", []))
        )
    )


def roman_release(name, size, typ, choices, parents, norm, path):
    key = roman_file(name, typ)
    if not key or size < (180_000_000 if typ == "MOVIE" else 20_000_000):
        return None
    if not any(p in norm(path) or p in norm(name) or roman_text(p) in key for p in parents):
        return None
    # Never infer an OVA or SP from a generic parent title.
    if typ != "MOVIE" and (typ != "OVA" or any(roman_text(p) == key for p in parents)):
        return None
    matches = []
    for aid, c in choices.items():
        if c["fmt"] != typ or not c["minutes"] or size < min(c["minutes"], 120) * 1_000_000:
            continue
        if not any(roman_title(t, typ) == key for t in c["titles"] if t):
            continue
        if typ != "MOVIE" and not any(
            roman_text(p) in key and len(key) - len(roman_text(p)) >= 5 for p in parents
        ):
            continue
        matches.append(aid)
    return matches[0] if len(matches) == 1 else None


def reserve_manual(found, meta, claims):
    """The private ledger owns its exact files, irrespective of later discovery results."""
    if not claims:
        return
    for k, record in list(found.items()):
        refs = record["refs"]
        for code, item in list(refs.items()):
            files = item["files"]
            for fingerprint in list(files):
                if (code, fingerprint) in claims:
                    del files[fingerprint]
            if not files:
                del refs[code]
            else:
                item["eps"] = sorted(set(files.values()))
        if not refs:
            del found[k]
            meta.pop(k, None)


def keep_manual_evidence(result, prior, claims, snapshots):
    """Keep undo possible while a claimed file still exists in the same private snapshot."""
    if not claims:
        return
    current = result["reviewEvidence"]
    for key, old in prior.get("reviewEvidence", {}).items():
        case = current.get(key, {})
        seen = {(f["code"], f["fp"]) for f in case.get("files", [])}
        keep = []
        for f in old["files"]:
            pair = (f["code"], f["fp"])
            if pair not in claims or pair in seen:
                continue
            snap = snapshots.get(pair[0], {})
            rows = snap.get("folders", {}).get(f["path"], [])
            if any(n == f["name"] and z == f["size"] for n, z in rows):
                keep.append(f)
        if not keep:
            continue
        partial = any(snapshots[f["code"]].get("partial") for f in keep)
        if case:
            case["files"].extend(keep)
            case["partial"] = bool(case.get("partial") or partial)
        else:
            current[key] = dict(old, files=keep, partial=partial)
            result["review"].append((old["owner"], old["season"], old["reason"]))
            result["reviewDetails"].append(
                dict(category="", detail="保留手动核对记录，撤销后可重新核对")
            )
            stats = result["reviewStats"]
            stats["raw"] += 1


def capture(out, j):
    if j.get("format") not in TYPES or j.get("episodes") != 1 or j.get("status") != "FINISHED":
        return
    when = j.get("startDate") or {}
    try:
        released = date(when["year"], when["month"], when["day"])
    except (KeyError, TypeError, ValueError):
        return
    if released > date.today() or not j.get("idMal"):
        return
    out[j["id"]] = dict(
        fmt=j["format"],
        date=released.isoformat(),
        mal=j["idMal"],
        titles=list((j.get("title") or {}).values()),
        minutes=j.get("duration") or 0,
        links={
            e["node"]["id"]
            for e in (j.get("relations") or {}).get("edges", [])
            if e.get("relationType")
            in ("PARENT", "SIDE_STORY", "SEQUEL", "PREQUEL", "SPIN_OFF", "ALTERNATIVE", "SUMMARY")
            and (e.get("node") or {}).get("type") == "ANIME"
            and e["node"].get("id")
        },
    )


def classify(s):
    if OVA.search(s):
        return "OVA"
    if MOVIE.search(s) or SIDE.search(s):
        return "MOVIE"
    if SPECIAL.search(s):
        return "SPECIAL"
    return ""


def candidates(folders):
    for path, rows in folders.items():
        parts = path.split("/")
        inner = parts[1:] or parts
        if any(SKIP.search(s) for s in inner):
            continue
        folder = next((p for p in reversed(inner) if classify(p) and not MULTI.search(p)), "")
        for name, size in rows:
            if size < 20_000_000 or not VIDEO.search(name) or SKIP.search(name):
                continue
            typ = classify(name)
            if not typ:
                if not folder or EPISODE.search(name):
                    continue
                typ = classify(folder)
            if typ == "MOVIE" and (
                size < 180_000_000
                or SPECIAL.search(name)
                or re.search(
                    r"(?i)(?:SP|NC)\d+\b|第\d+[集话話]|episode[ _.-]*0|prologue|みどころ", name
                )
            ):
                continue
            if typ != "MOVIE" and (MOVIE.search(folder) and not OVA.search(name)):
                continue
            yield path, name, size, typ, folder


def select_file(path, name, size, typ, folder, choices, parent, norm):
    """Require explicit release evidence. A season number, file size or year alone cannot select a film."""
    movie = typ == "MOVIE"
    own = norm(name.rsplit(".", 1)[0])
    group = norm(folder)
    tree = norm(path)
    if not any(v in tree or v in own for v in parent):
        return None
    labels = name + " " + folder
    side = bool(SIDE.search(labels))
    sn = S00.search(name)
    eligible = []

    def exact_match(text, aliases):
        # A short alias such as "M2" must never match "M25" or another film's subtitle.
        return max(
            (len(v) for v in aliases if v in text and TECH.match(text.partition(v)[2])), default=0
        )

    for aid, c in choices.items():
        if movie != (c["fmt"] == "MOVIE"):
            continue
        aliases = c["names"]
        if c["minutes"] and size < min(c["minutes"], 120) * 1_000_000:
            continue
        if sn and c.get("number") and int(sn[1]) != c["number"]:
            continue
        if movie and side and not c["side"]:
            continue
        if movie and not side and c["side"] and not any(v in own or v in group for v in aliases):
            continue
        exact = exact_match(own, aliases)
        sub = exact_match(group, aliases)
        if not exact and any(v in own for v in aliases):
            continue
        if movie and not exact and not sub:
            continue
        if not movie and not c.get("singleton") and not sn and not (exact or sub):
            continue
        if not movie and not exact and not sub:
            if not (
                OVA.search(name) or SPECIAL.search(name) or (folder and not MULTI.search(folder))
            ):
                continue
            if re.search(
                r"(?i)(?:ova|oad|special|sp|extra[ _.-]*episode)[ ._-]*0*[2-9]\d*(?!\d)", name
            ):
                continue
        eligible.append(((int(bool(exact)), max(exact, sub), int(bool(sub))), aid))
    if not eligible:
        return None
    best = max(s for s, k in eligible)
    winners = [k for s, k in eligible if s == best]
    if not movie and best[1] == 0:
        # A generic OVA tag is only usable for a unique associated release.
        if len([1 for c in choices.values() if c["fmt"] != "MOVIE"]) != 1:
            return None
    if len(winners) != 1:
        return None
    return winners[0]


class Specials:
    """Resolve a stable S00 episode. Do not infer episode one from a missing season number."""

    def __init__(self, S, limit=14):
        self.S = S
        self.limit = limit

    @lru_cache(None)
    def season(self, tid):
        S = self.S
        path = S.CACHE / ("specials_" + tid + ".json")
        cached = S.read(path) if path.exists() else {}
        if cached.get("time", 0) > time.time() - 86400 * 30 or self.limit <= 0:
            return cached.get("episodes", [])
        try:
            key = S.tmdbkey()
            if not key:
                return []
            self.limit -= 1
            j = S.get(
                "https://api.themoviedb.org/3/tv/" + tid + "/season/0",
                "tv",
                {"api_key": key, "language": "zh-CN"},
            )
            if j.get("season_number") != 0:
                return []
            rows = [
                [
                    e["episode_number"],
                    e.get("air_date"),
                    e.get("name") or "",
                    (e.get("overview") or "")[:900],
                ]
                for e in j["episodes"]
                if e.get("season_number") == 0
                and str(e.get("show_id") or tid) == tid
                and type(e.get("episode_number")) == int
                and e["episode_number"] > 0
            ]
            S.save(path, dict(time=int(time.time()), episodes=rows))
            return rows
        except Exception as exc:
            if getattr(getattr(exc, "response", None), "status_code", None) in (401, 403, 429):
                self.limit = 0
            return cached.get("episodes", [])

    def episode(self, tid, c):
        path = self.S.CACHE / ("tv_" + tid + ".json")
        slot = (
            next(((d, n) for s, d, n in self.S.read(path).get("seasons", []) if s == 0), None)
            if path.exists()
            else None
        )
        if c.get("number"):
            if slot and slot[1] and c["number"] > slot[1]:
                return None
            return c["number"], "", ""
        if not slot:
            return None
        when = c["date"]
        if slot[1] == 1 and slot[0] != when:
            return None
        # A single dated special has a unique mapping, even if the episode API is unavailable.
        if slot[1] == 1 and slot[0] == when and not c.get("synthetic"):
            return 1, "", ""
        rows = self.season(tid)
        matched = [(n, title, desc) for n, d, title, desc in rows if d == when]
        if len(matched) == 1:
            return matched[0]
        if not rows and slot == (when, 1):
            return 1, "", ""
        return None


def attach(snapshots, pools, selected, bg, films, graph, found, meta, review, M, S):
    by_al = defaultdict(list)
    for q in bg.values():
        if q.get("al") in films:
            by_al[q["al"]].append(q)
    known = {v.get("al"): k for k, v in selected.items() if v.get("al")}
    roots = {}
    for k, q in selected.items():
        if re.fullmatch(r"tv/[1-9]\d*(?:/season/[1-9]\d*(?:/episode/\d+)?)?", q.get("route", "")):
            root = M.short(q["route"])

            def order(v):
                return (v["route"] != root, v.get("sn") or 1, v.get("date") or "9999")

            if root not in roots or order(q) < order(roots[root]):
                roots[root] = q
    specials = Specials(S)
    verified = {}
    blocked = set()
    seen_routes = defaultdict(set)
    alias_to_work = defaultdict(set)
    for key, v in selected.items():
        if v.get("route"):
            alias_to_work[v["route"]].add(key)

    @lru_cache(32768)
    def norm(v):
        s = unicodedata.normalize("NFKC", v).lower()
        s = re.sub(r"(?i)(?<![a-z])the(?![a-z])", "", s)
        return M.norm(s)

    def aliases(source):
        return {
            n
            for s in source
            if isinstance(s, str)
            and s
            and len(s) < 300
            and len(n := norm(s)) >= (3 if re.search("[一-龥ぁ-ヿ]", s) else 6)
        }

    def names(q):
        return [q.get("cn"), q.get("jp"), q.get("title")] + (q.get("alias") or [])[:80]

    related = defaultdict(set)
    for aid, f in films.items():
        for v in f["links"]:
            related[v].add(aid)

    def choices_for(q, root, parents):
        a = q.get("al")
        direct = related[a] | graph.get(a, set())
        path = S.CACHE / ("tv_" + root.split("/")[1] + ".json")
        one = (
            next((d for s, d, n in S.read(path).get("seasons", []) if s == 0 and n == 1), None)
            if path.exists()
            else None
        )
        # Include the second film in a verified film-to-film sequel chain.
        near = set(direct)
        for aid in direct:
            if films.get(aid, {}).get("fmt") == "MOVIE":
                near.update(
                    i for i in films[aid]["links"] if films.get(i, {}).get("fmt") == "MOVIE"
                )
        result = {}
        for aid in sorted(near):
            f = films.get(aid)
            if not f:
                continue
            opts = by_al[aid]
            if aid in known:
                key = known[aid]
                b = selected[key]
            elif len(opts) == 1:
                b = opts[0]
                key = str(b["bg"])
            elif (
                not opts
                and f["fmt"] != "MOVIE"
                and 0 < aid < 10000000
                and LOCAL_BASE + aid not in bg
            ):
                key = str(LOCAL_BASE + aid)
                b = dict(
                    bg=int(key),
                    cn="",
                    jp=f["titles"][0] or "",
                    date=f["date"],
                    summary="",
                    chars=[],
                    tags=[],
                    alias=[],
                    score=None,
                    count=0,
                    sn=0,
                    fmt=f["fmt"].lower(),
                    platform=0,
                    mal=f["mal"],
                    al=aid,
                    route="",
                    localOnly=True,
                )
            else:
                continue
            if b.get("mal") != f["mal"] or b.get("date", "")[:4] != f["date"][:4]:
                continue
            r = b.get("route") or ""
            sm = ROUTE.fullmatch(r)
            if f["fmt"] == "MOVIE":
                if not re.fullmatch("movie/[1-9][0-9]*", r):
                    continue
            elif r and not (r in {root, root + "/season/0"} or sm and r.startswith(root + "/")):
                continue
            titles = names(b) + f["titles"]
            unique = aliases(titles) - parents
            unique = {s for s in unique if any(p in s for p in parents) or len(s) >= 8}
            if f["fmt"] != "MOVIE":
                unique = {
                    s
                    for s in unique
                    if not any(
                        s.replace(p, "")
                        in {"ova", "special", "sp", "oad", "特別篇", "特别篇", "番外篇"}
                        for p in parents
                    )
                }
                if f["minutes"] < 5:
                    continue
            result[aid] = dict(
                f,
                base=b,
                key=key,
                names=unique,
                side=any(SIDE.search(s or "") for s in titles),
                number=int(sm[2]) if sm else 0,
                synthetic=b.get("localOnly"),
                singleton=one == f["date"],
            )
        return result

    for code, (owner, _, _) in pools.items():
        q = selected.get(owner)
        if not q or not q.get("al"):
            continue
        root = M.short(q["route"])
        if root not in roots or q["al"] in films:
            continue
        base = roots[root]
        parents = aliases(names(base) + names(q))
        if not parents:
            continue
        hits = list(candidates(snapshots[code]["folders"]))
        if not hits:
            continue
        choices = choices_for(q, root, parents)
        if not choices:
            continue
        for path, name, size, typ, folder in hits:
            aid = select_file(path, name, size, typ, folder, choices, parents, norm)
            if not aid and not (SIDE.search(folder) and not SIDE.search(name)):
                aid = roman_release(name, size, typ, choices, parents, norm, path)
            if not aid:
                continue
            c = choices[aid]
            b = dict(c["base"])
            k = c["key"]
            if c["fmt"] != "MOVIE":
                match = specials.episode(root.split("/")[1], c)
                if not match:
                    continue
                n, title, desc = match
                sn = S00.search(name)
                if sn and int(sn[1]) != n:
                    continue
                b["route"] = root + "/season/0/episode/" + str(n)
                b["sn"] = 0
                if b.get("localOnly"):
                    label = "OVA" if c["fmt"] == "OVA" else "特别篇"
                    short = (
                        title
                        if re.search("[一-龥]", title) and not re.fullmatch(r"第\s*\d+\s*集", title)
                        else ""
                    )
                    b["cn"] = (
                        (base["cn"] or base["jp"])
                        + " "
                        + label
                        + (" · " + short[:75] if short else "")
                    )
                    b["summary"] = desc
            if alias_to_work[b["route"]] - {k}:
                continue
            if k in verified and (
                verified[k]["root"] != root or verified[k]["route"] != b["route"]
            ):
                blocked.add(k)
                continue
            row = verified.setdefault(
                k,
                dict(
                    root=root,
                    season=0,
                    type=c["fmt"],
                    verifiedExtra=True,
                    route=b["route"],
                    parentName=base["cn"] or base["jp"],
                    refs={},
                    q=b,
                    owners=set(),
                ),
            )
            row["owners"].add(owner)
            row["refs"].setdefault(code, dict(files={}, eps=[1]))["files"][fp(path, name, size)] = 1
            seen_routes[b["route"]].add(k)
    for k, row in verified.items():
        if k in blocked or len(seen_routes[row["route"]]) != 1:
            continue
        q = row.pop("q")
        owners = row.pop("owners")
        if k not in selected:
            meta[k] = q
        found[k] = row
        for owner in owners:
            for reason in (
                ["剧场版待核对"] if row["type"] == "MOVIE" else ["OVA 待核对", "特别篇待核对"]
            ):
                review.discard((owner, 0, reason))


def local_ids(meta, records):
    for k, q in meta.items():
        if q.get("localOnly"):
            row = records[k]
            row["uid"] = "anilist:" + str(q["al"])
            row["bangumi_id"] = None
            row["ratings"].pop("bangumi", None)

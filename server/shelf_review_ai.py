"""Rank unresolved releases on the NAS. Never grant access to a source or create a job.

Use the existing BGE model locally. Public suggestions only use official titles and
a fixed vocabulary. Paths, raw release strings and vector caches remain private.
"""

import datetime
import re
import sqlite3
import unicodedata
from collections import defaultdict
from difflib import SequenceMatcher
from functools import lru_cache
from html import unescape

import shelf_companions as extras
import shelf_release_match as tags

LABEL = {
    "OVA": "OVA",
    "SPECIAL": "特别篇",
    "MOVIE": "剧场版",
    "TV": "季度",
    "ONA": "网络动画",
    "TV_SHORT": "短篇",
}
SIDE = {"OVA", "SPECIAL", "MOVIE", "TV_SHORT"}
TV = {"TV", "ONA", "TV_SHORT", "WEB"}
REL = {"PARENT", "SEQUEL", "PREQUEL", "SIDE_STORY", "SPIN_OFF", "ALTERNATIVE", "SUMMARY"}
UNSAFE = re.compile(
    r"(?i)https?:|[/\\<>]|[\x00-\x1f]|quark\.cn|token=|cookie=|提取码|密码|密钥|\.(?:mp4|mkv|exe|zip|7z|rar)\b"
)
NUM = re.compile(r"(?i)(?<![a-z])(?:ova|oad|oav|sp|specials?)[ ._#-]*(\d{1,3})(?!\d)")
VERSION = re.compile(
    r"(?i)(?:[\[ (._-]|^)(?:v[2-9]|rev\d?|fin|end|enc|sub|main10p?|[123]audio|jpsc|ch[st]|jpn|jp|gb|big5|zh|hant|hans|jp[+-]cn|ddp\d\.\d|atm[o0]s|hdr10|10bits?|dts|assx?\d?|[a-f0-9]{8})(?=$|[^a-z0-9])"
)
STEM = re.compile(
    r"(?i)(?<![a-z])(?:s\d{1,2}e\d{1,3}|ep(?:isode)?[._# -]*\d{1,3}|(?:ova|oad|oav|special|sp)[ ._#-]*\d{1,3})(?![a-z0-9])|第\s*\d+\s*[集话話]"
)
GENERIC = re.compile(
    r"(?i)^(?:\d+|episode|part|vol|dvd|dvdrom|bluray|main|fin|complete|version|合集|正片|高清|特典|总集篇|小剧场|未放送|字幕组?|短篇|附录|番外|番外篇|外传|sp|ova|oad|剧场版|movie|extras?|ma10p?|specials?)$"
)
MINI = re.compile(
    r"(?i)mini[\s_.-]*(?:anime|gekijou?)|short[ ._-]*anime|小[剧劇][场場]|迷你|ミニ[ア劇]"
)
NUMERIC = re.compile(r"(?i)(?:\bpart[._ -]*|#|第)?[0-9]+")
ANCHORS = {
    "音乐或片头片尾": (
        "片头曲 片尾曲 无字幕主题曲",
        "opening ending theme song music video",
        "オープニング エンディング 主題歌",
    ),
    "访谈或宣传素材": (
        "演职员访谈 宣传预告 幕后制作花絮",
        "cast interview making of promotional video TV spots",
        "スタッフ インタビュー プロモーションビデオ",
    ),
    "短篇或小剧场": (
        "动画小剧场 迷你动画 短篇",
        "mini anime short animation mini gekijou",
        "ミニアニメ ちび劇場",
    ),
    "广播或声音特典": (
        "广播剧 配音特典",
        "voice drama audio drama radio commentary",
        "ボイスドラマ オーディオコメンタリー",
    ),
    "总集篇或回顾": ("动画总集篇 剧情回顾", "recap summary compilation", "総集編 振り返り"),
}


def capture(records, j):
    """Include multi-episode specials omitted by the stricter single-file index."""
    if (
        j.get("format") not in SIDE
        or not j.get("id")
        or j.get("status") not in ("FINISHED", "RELEASING")
    ):
        return
    d = j.get("startDate") or {}
    if not d.get("year") or d["year"] > datetime.date.today().year:
        return
    names = [n for n in (j.get("title") or {}).values() if isinstance(n, str) and n]
    parents = {
        e["node"]["id"]
        for e in (j.get("relations") or {}).get("edges", [])
        if e.get("relationType") in REL
        and (e.get("node") or {}).get("type") == "ANIME"
        and e["node"].get("id")
    }
    records[j["id"]] = dict(
        mal=j.get("idMal"),
        typ=j["format"],
        names=names,
        links=parents,
        year=d["year"],
        episodes=j.get("episodes"),
    )


def public_title(s):
    if not isinstance(s, str) or len(s) > 145 or UNSAFE.search(s):
        return ""
    return " ".join(s.split())[:110]


def context(review, pending, selected, bg, al, infos, pools, graph, records):
    """Build a bounded candidate pool, using relationships, never a global fuzzy search."""
    owners = {k[0] for k in review if k[0]}
    reverse = defaultdict(set)
    for aid, f in records.items():
        for p in f["links"]:
            reverse[p].add(aid)
    byal = defaultdict(list)
    for q in bg.values():
        if q.get("al"):
            byal[q["al"]].append(q)
    byroot = defaultdict(set)
    for q in selected.values():
        if q.get("al") and (q.get("route") or "").startswith("tv/"):
            byroot[q["route"].split("/season/")[0]].add(q["al"])
    direct = defaultdict(set)
    for code, (o, links, qs) in pools.items():
        if o in owners:
            direct[o].update(qs[k]["al"] for k in links if k in qs)
    result = {}
    for o in sorted(owners):
        q = selected.get(o, {})
        aid = q.get("al")
        if not aid:
            continue
        root = (q.get("route") or "").split("/season/")[0]
        primary = direct[o] | reverse[aid] | set(graph.get(aid, ())) | {aid}
        all_ids = set(primary)
        for sibling in byroot.get(root, ()):
            all_ids.update(reverse[sibling])
            all_ids.update(graph.get(sibling, ()))
        for first in sorted(primary):
            if records.get(first, {}).get("typ") == "MOVIE":
                all_ids.update(records[first]["links"])
        candidates = []
        for cid in sorted(all_ids):
            x = al.get(str(cid), {})
            if x.get("status") in ("NOT_YET_RELEASED", "CANCELLED"):
                continue
            f = records.get(cid, {})
            typ = f.get("typ") or x.get("fmt")
            if typ not in LABEL:
                continue
            b = byal.get(cid, [])
            subject = q if cid == aid else b[0] if len(b) == 1 else {}
            info = infos.get(cid, {})
            route = subject.get("route") or ""
            season = 0
            if typ in TV:
                if not root.startswith("tv/") or route.split("/season/")[0] != root:
                    if typ != "TV_SHORT":
                        continue
                m = re.search(r"/season/(\d+)", route)
                season = int(m[1]) if m else subject.get("sn") or 1
                if (
                    "/episode/" in route
                    and subject.get("sn")
                    and re.search(r"第[零一二三四五六七八九十\d]+季", subject.get("cn") or "")
                ):
                    season = subject["sn"]
            raw = [
                subject.get("cn"),
                subject.get("jp"),
                x.get("jp"),
                x.get("name"),
                *f.get("names", []),
                *(info.get("title") or {}).values(),
            ]
            title = next((public_title(t) for t in raw if public_title(t)), None)
            if not title:
                continue
            raw.extend((subject.get("alias") or [])[:22])
            names = list(
                dict.fromkeys(
                    n.split("|")[-1] for n in raw if isinstance(n, str) and 1 < len(n) <= 155
                )
            )
            date = subject.get("date") or ""
            year = str(f.get("year") or x.get("year") or date[:4])
            candidates.append(
                dict(
                    aid=cid,
                    bg=subject.get("bg") or (int(o) if cid == aid and o.isdigit() else None),
                    relatedMal=f.get("mal") or x.get("mal") or info.get("idMal"),
                    ambiguous=len(b) > 1 and cid != aid,
                    title=title,
                    names=names,
                    typ=typ,
                    season=season,
                    year=int(year) if year.isdigit() else 0,
                    episodes=f.get("episodes") or info.get("episodes") or 0,
                    direct=cid in primary,
                    own=cid == aid,
                    route=route,
                    mal=subject.get("mal"),
                )
            )
        result[o] = candidates
    return result


def vectors(texts):
    """Read only requested rows. Use a separate cache from the synopsis model."""
    if not texts:
        return {}
    import vectors34 as V

    db = sqlite3.connect("review-vectors.db", timeout=5)
    try:
        db.execute(
            "create table if not exists titles(k blob primary key, vec blob not null) without rowid"
        )
        words = {V.key(t): t for t in sorted(texts)}
        out = {}
        keys = list(words)
        for i in range(0, len(keys), 400):
            ids = keys[i : i + 400]
            sql = "select k,vec from titles where k in (" + ",".join("?" * len(ids)) + ")"
            for k, v in db.execute(sql, ids):
                if len(v) == 1024:
                    out[words[k]] = V.np.frombuffer(v, dtype="<f2").astype("float32")
        todo = sorted(texts - out.keys(), key=lambda t: (len(t), t))
        if todo and not hasattr(V, "model"):
            V.load_model()
        for i in range(0, len(todo), 40):
            batch = todo[i : i + 40]
            matrix = V.embed(batch).astype("<f2")
            with db:
                db.executemany(
                    "insert or replace into titles values(?,?)",
                    [(V.key(t), v.tobytes()) for t, v in zip(batch, matrix)],
                )
            for t, v in zip(batch, matrix):
                out[t] = v.astype("float32")
        return out
    finally:
        db.close()


def _plain(s):
    s = unicodedata.normalize("NFKC", unescape(s))
    s = tags._FORMAT.sub(" ", STEM.sub(" ", s))
    return re.sub(r"[\W_]+", " ", s.lower()).strip()[:108]


def _meaningful(s):
    return len(s) >= 3 and not GENERIC.fullmatch(s) and bool(re.search(r"[a-z一-龥ぁ-ヿ]", s))


NUM_SUFFIX = re.compile(
    r"(?i)(?:\b(?:OVA|OAD|SP|SPECIAL|OAV)\b[ ._-]*|[\[ #_-])(\d{1,3})(?=\]|[ ._()\-]|$)"
)


def marked_no(name):
    if m := NUM.search(name):
        return int(m[1])
    if MINI.search(name) or re.search(r"(?i)(?<![a-z])(?:ova|oad|sp|special)(?![a-z])", name):
        part = tags._TECH.sub(" ", name.rsplit(".", 1)[0])
        if re.search(r"\d+\.\d+", part):
            return 0
        if m := NUM_SUFFIX.search(part):
            return int(m[1])
    return 0


def file_kinds(rows):
    # Release markers on the file itself take precedence over the box title.
    out = set()
    for _, _, typ, files in rows:
        for name, _ in files:
            if extras.OVA.search(name):
                out.add("OVA")
            elif extras.SPECIAL.search(name) or MINI.search(name):
                out.add("SPECIAL")
            elif extras.MOVIE.search(name):
                out.add("MOVIE")
            else:
                out.add(typ)
    return out


def marks(rows):
    """Render only known tokens and numeric ranges, never fragments of private names."""
    seen = defaultdict(set)
    for _, _, _, files in rows:
        for name, _ in files:
            if m := extras.S00.search(name):
                seen["S00E"].add(int(m[1]))
            elif m := re.search(r"(?i)(?<![a-z])(OVA|OAD|OAV|SP|SPECIAL)(?![a-z])", name):
                label = m[1].upper()
                seen["SP" if label == "SPECIAL" else label].add(marked_no(name))
            elif m := re.search(r"(?i)(?<![a-z])S([1-9]\d?|0[1-9])E(\d{1,3})(?!\d)", name):
                seen[f"S{int(m[1]):02d}E"].add(int(m[2]))
            elif MINI.search(name):
                seen["小剧场"].add(0)
    result = []
    for label, nums in sorted(seen.items())[:3]:
        spans = []
        for n in sorted(nums - {0}):
            if spans and n == spans[-1][1] + 1:
                spans[-1][1] = n
            else:
                spans.append([n, n])
        out = "、".join(f"{x:02d}" if x == y else f"{x:02d}–{y:02d}" for x, y in spans[:4])
        if len(spans) > 4:
            out += "等"
        if not out or not label.endswith("E"):
            label += " "
        result.append((label + out).strip())
    return "、".join(result)


def features(rows):
    probes = []
    marked = set()
    years = set()
    mini = False
    for code, path, typ, files in rows:
        for name, size in files:
            mini |= bool(MINI.search(name))
            if n := marked_no(name):
                marked.add(n)
            years.update(int(y) for y in tags._YEAR.findall(name))
            labels = list(tags._file_words(name))
            word = VERSION.sub(" ", extras._ENCODE.sub(" ", labels[0]))
            word = re.sub(
                r"(?i)(?:\b(?:dvd(?:rip)?|mp4|mkv|dts[ .-]?hd|aacx\d|ass|srt|pgs|hd|flacx\d|opusx\d|chap|sd[r]?|sub)\b|[中日]文字幕|日本語字幕|字幕)",
                " ",
                word,
            )
            word = tags._YEAR.sub(" ", word)
            if typ != "MOVIE":
                word = re.sub(
                    r"\[\s*\d{1,3}(?:\(\d{1,3}\))?\s*\]|(?<!\d) - \d{1,3}(?=\W|$)", " ", word
                )
                if NUM.search(name) or extras.OVA.search(name):
                    word = re.sub(
                        r"(?i)(?<![a-z])(?:ova|oad|oav|sp|special)\s*[-_. ]*\d{1,3}(?!\d)",
                        " ",
                        word,
                    )
            word = _plain(word)
            if _meaningful(word):
                probes.append(word)
    # Keep a range of encodes and titles without embedding every episode.
    queries = list(dict.fromkeys(probes))[:8]
    count = (
        len(marked)
        if marked and marked == set(range(1, len(marked) + 1))
        else -max(marked)
        if marked
        else 0
    )
    return queries, count, years, mini


def prepare(key, rows, options):
    owner, sn, _ = key
    kinds = file_kinds(rows)
    kind = next(iter(kinds)) if len(kinds) == 1 else "MIXED"
    queries, count, years, mini = features(rows)
    eligible = []
    for c in options:
        if kind == "MIXED":
            continue
        typ = c["typ"]
        if kind == "TV":
            if typ not in TV or not sn or c["season"] != sn:
                continue
        elif kind == "MOVIE":
            if typ != "MOVIE" and not c["route"].startswith("movie/"):
                continue
        elif typ not in ("OVA", "SPECIAL", "TV_SHORT"):
            continue
        if c["own"] and typ != kind:
            continue
        if years and len(years) == 1 and c["year"] and c["year"] not in years:
            continue
        if abs(count) > 1 and c["episodes"] and c["episodes"] < abs(count):
            continue
        if (
            kind == "SPECIAL"
            and typ == "OVA"
            and not mini
            and not count
            and not any(extras.OVA.search(n) for *_, f in rows for n, z in f)
        ):
            continue
        if mini and typ == "MOVIE":
            continue
        names = list(dict.fromkeys(t for t in map(_plain, c["names"]) if _meaningful(t)))
        if names:
            eligible.append((c, names[:7]))
    eligible.sort(
        key=lambda r: (
            not r[0]["direct"],
            r[0]["typ"] != kind,
            not (count and r[0]["episodes"] == count),
            r[0]["aid"],
        )
    )
    return kind, queries, count, years, mini, eligible[:22]


def _similar(a, b):
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def rank(job, emb, norm):
    kind, queries, count, years, mini, choices = job
    proposals = []
    for c, names in choices:
        best = None
        for text in queries:
            a = norm(text)
            if not a:
                continue
            for title in names:
                b = norm(title)
                if not b:
                    continue
                cos = float(emb[text] @ emb[title]) if emb else 0.0
                # Fold macron spellings in advisory comparisons only. Duplicate
                # suppression below still requires its independent exact checks.
                alias = extras.season_alias(text) if len(a) >= 8 else ""
                literal = a == b or bool(alias and alias == extras.season_alias(title))
                ratio = 1.0 if literal else _similar(a, b) if 0.54 <= len(a) / len(b) <= 1.84 else 0
                value = 0.58 * cos + 0.42 * ratio if emb else ratio
                item = (value, literal, cos, ratio, text, title)
                if not best or item > best:
                    best = item
        value, literal, cos, ratio, txt, label = best or (0.0, False, 0.0, 0.0, "", "")
        match_count = count > 1 and count == c["episodes"]
        match_year = bool(c["year"] and years == {c["year"]})
        # A bare franchise title alone cannot distinguish multiple releases.
        if not c["direct"] and not literal and not (ratio >= 0.85 and cos > 0.87):
            continue
        if not literal and not (emb and cos >= 0.79 and ratio >= 0.55) and not match_count:
            continue
        if kind == "SPECIAL" and c["typ"] == "OVA" and not literal and not match_count:
            continue
        score = (
            value
            + 0.07 * match_count
            + 0.04 * match_year
            + 0.025 * c["direct"]
            + 0.02 * (kind == c["typ"])
        )
        proposals.append((score, c, literal, cos, ratio, match_count, match_year))
    proposals.sort(key=lambda z: (-z[0], z[1]["aid"]))
    suggestions = []
    for score, c, literal, cos, ratio, hascount, hasyear in proposals:
        if len(suggestions) >= 3 or score < proposals[0][0] - 0.085:
            break
        unique = len(proposals) == 1 or score == proposals[0][0] and score > proposals[1][0] + 0.055
        why = []
        if literal:
            why.append("片名或别名相同")
        elif cos >= 0.76 and ratio >= 0.46:
            why.append("BGE 片名相似")
        if hascount:
            why.append(f"编号连续且共 {count} 集")
        if hasyear:
            why.append("年份相符")
        why.append("同系列" if c["direct"] else "关联作品")
        strong = (
            unique
            and c["direct"]
            and (
                literal
                and (hascount or hasyear)
                or cos >= 0.93
                and ratio >= 0.88
                and (hascount or hasyear)
            )
        )
        suggestions.append(
            dict(
                aid=c["aid"],
                title=c["title"],
                year=c["year"],
                type=LABEL[c["typ"]],
                basis="、".join(why),
                level="strong" if strong else "possible",
            )
        )
    note = ""
    if emb and queries:
        if suggestions:
            note = "BGE 比较了同系列片名和别名，具体版本仍需核对"
        else:
            values = sorted(
                (
                    (max(float(emb[t] @ emb[a]) for t in queries for a in examples), k)
                    for k, examples in ANCHORS.items()
                ),
                reverse=True,
            )
            if values[0][0] >= 0.79 and values[0][0] - values[1][0] > 0.06:
                note = "BGE 提示可能是" + values[0][1] + "，仍需核对"
    return suggestions, note


def duplicate(job, rows, existing, emb, norm):
    """A semantic match can close only an existing, uniquely identified work.

    Never bind a file, create a work or suppress a partial set based on similarity.
    Require unambiguous metadata and supporting evidence for every single encode.
    """
    kind, queries, count, years, mini, choices = job
    if not queries or kind == "MIXED" or mini or len(years) > 1 or count < 0:
        return False
    matches = 0
    for c, names in choices:
        known = existing.get(c["aid"], [])
        if len(known) != 1 or not c["direct"] or not c["mal"] or not c["year"]:
            continue
        q = known[0]
        if (
            q.get("mal") != c["mal"]
            or not q.get("route")
            or (q.get("date") or "")[:4] != str(c["year"])
        ):
            continue
        if years and years != {c["year"]}:
            continue
        total = c["episodes"]
        if kind == "TV":
            if not total or total < 3 or "/episode/" in q["route"] or q["route"] != c["route"]:
                continue
        elif kind == "MOVIE":
            if (
                not c["own"]
                or c["typ"] != "MOVIE"
                or not re.fullmatch(r"movie/[1-9]\d*", q["route"])
            ):
                continue
        else:
            if not total or c["typ"] != kind:
                continue
            if not c["own"] and not extras.ROUTE.fullmatch(q["route"]):
                continue
            if total > 1 and count and count != total:
                continue
            if not c["own"] and len(choices) != 1:
                continue

        def one_file(name, size):
            if not extras.VIDEO.search(name) or extras.SKIP.search(name) or size < 20_000_000:
                return False
            if re.search(
                r"(?i)\d{1,3}\.\d(?!\d)|未播|未放送|特典|小剧场|外传|(?<![a-z])(?:digest|clip|menu|spot|interview|notice|preview|omake|music|digest|logo|demo|storyboard)(?![a-z])",
                name,
            ):
                return False
            if kind == "MOVIE" and (
                size < 150_000_000
                or extras.SPECIAL.search(name)
                or extras.OVA.search(name)
                or re.search(r"(?i)s\d+e\d+", name)
            ):
                return False
            if kind != "MOVIE" and extras.MOVIE.search(name):
                return False
            if kind not in ("MOVIE", "TV") and total == 1:
                if marked_no(name) > 1:
                    return False
                if not c["own"] and (not extras.OVA.search(name) or NUM.search(name)):
                    return False
            words = features([("", "", kind, [(name, size)])])[0]
            if len(words) != 1 or words[0] not in emb:
                return False
            text = words[0]
            if len(text) >= 108:
                return False
            a = norm(text)
            for label in names:
                b = norm(label)
                if not b or not tags._strong(b) or NUMERIC.findall(a) != NUMERIC.findall(b):
                    continue
                if float(emb[text] @ emb[label]) < 0.932:
                    continue
                if a == b and (c["own"] or total > 1 or len(b) >= 10):
                    return True
                if (
                    kind == "MOVIE"
                    and c["own"]
                    and len(b) >= 10
                    and years
                    and _similar(a, b) >= 0.94
                ):
                    return True
            return False

        def each(files):
            if total and total > 1:
                nums = set()
                for name, _ in files:
                    n = marked_no(name)
                    if not n:
                        digits = NUM_SUFFIX.findall(tags._TECH.sub(" ", name.rsplit(".", 1)[0]))
                        if len(digits) != 1:
                            return False
                        n = int(digits[0])
                    nums.add(n)
                if nums != set(range(1, total + 1)):
                    return False
            return all(one_file(name, size) for name, size in files)

        if all(each(files) for *_, files in rows):
            matches += 1
    return matches == 1


def assist(remaining, details, groups, options, norm, works, embed=vectors, *, unresolved=None):
    jobs = {}
    texts = set()
    for key, rows in groups.items():
        if not rows:
            continue
        by_kind = defaultdict(list)
        for code, path, typ, files in rows:
            split = defaultdict(list)
            for item in files:
                kind = next(iter(file_kinds([(code, path, typ, [item])])))
                split[kind].append(item)
            for kind, part in split.items():
                by_kind[kind].append((code, path, kind, part))
        jobs[key] = []
        for kind, part in sorted(by_kind.items()):
            job = prepare(key, part, options.get(key[0], []))
            jobs[key].append((job, part))
            texts.update(job[1])
            if job[1]:
                for _, names in job[-1]:
                    texts.update(names)
    if texts:
        for group in ANCHORS.values():
            texts.update(group)
    try:
        emb = embed(texts)
    except Exception as exc:
        print("BGE review unavailable", type(exc).__name__, flush=True)
        emb = {}
    checked = 0
    suggested = 0
    resolved = set()
    existing = defaultdict(list)
    for q in works.values():
        if q.get("al"):
            existing[q["al"]].append(q)
    for key, d in zip(remaining, details):
        if key not in jobs:
            continue
        parts = jobs[key]
        if emb and any(job[1] for job, part in parts):
            checked += 1
            if key[2] not in ("平台编号待核对", "分季编号待核对", "分篇待核对"):
                parts = [
                    (job, part)
                    for job, part in parts
                    if not duplicate(job, part, existing, emb, norm)
                ]
            if not parts:
                resolved.add(key)
                continue
        if unresolved is not None:
            unresolved[key] = [row for job, part in parts for row in part]
        suggestions = []
        note = ""
        for job, part in parts:
            proposals, signal = rank(job, emb, norm)
            # A high-scoring file in a mixed pack does not identify its neighbours.
            if len(parts) > 1 or any(not extras.VIDEO.search(n) for *_, f in part for n, z in f):
                for p in proposals:
                    p["level"] = "possible"
            if signal and (proposals or not note):
                note = signal
            suggestions.extend(proposals)
        suggestions.sort(key=lambda item: item["level"] != "strong")
        suggestions = suggestions[:3]
        if len(parts) > 1:
            d.update(
                cause="多种类型混放",
                detail=d["detail"].split("，")[0]
                + "，包含"
                + "、".join(LABEL[j[0]] for j, _ in parts)
                + "，需逐个核对",
            )
        elif job[0] != "TV" and d["category"] != LABEL[job[0]]:
            old = d["category"]
            d.update(
                category=LABEL[job[0]],
                cause="目录与文件类型不同",
                detail=d["detail"].split("，")[0] + "，所在目录标记为" + old + "，以文件标记为准",
            )
        visible = marks([row for job, part in parts for row in part])
        if visible:
            d["detail"] += "，文件标记 " + visible
        if suggestions:
            d["suggestions"] = suggestions
        if note:
            d["aiNote"] = note
            if suggestions:
                suggested += 1
    print(
        "BGE review",
        len(texts),
        "embeddings",
        checked,
        "groups",
        suggested,
        "suggested",
        flush=True,
    )
    details[:] = [d for k, d in zip(remaining, details) if k not in resolved]
    remaining[:] = [k for k in remaining if k not in resolved]
    return dict(aiChecked=checked, aiSuggested=suggested, aiResolved=len(resolved))

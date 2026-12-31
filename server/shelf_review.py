"""Reconcile discovery groups against existing works and per-file evidence.

Only the category, counts and fixed explanations enter the public catalog. A group
stays open if even one unexplained file remains. This module never queues a job.
"""

import hashlib
import re
import unicodedata

import shelf_companions as extras
import shelf_release_match as releases
import shelf_review_ai as ai

LABEL = {"TV": "季度", "OVA": "OVA", "SPECIAL": "特别篇", "MOVIE": "剧场版"}
AUX = re.compile(
    r"(?<![a-z])(?:nc[ ._-]*)?(?:op|ed|opening|ending|endcard|opning|credit[s]?|"
    r"commentary|audio[ ._-]*(?:drama|commentary)|interview|soundtrack|ost|"
    r"story[ ._-]*board|music[ ._-]*video|making[ ._-]*of|teaser|trailers?|"
    r"commercials?|promotional[ ._-]*video|promo|disc[ ._-]*menu|creditless|"
    r"clean[ ._-]*(?:op|ed)|textless|picture[ ._-]*gallery|radio|talk[ ._-]*show|"
    r"op[ ._&+-]*ed|nco[peds]+|nc(?:opening|ending)|bd[ ._-]*menu|menu|"
    r"pv|cm|mv|music[ ._-]*clip|web[ ._-]*preview|special[ ._-]*interview|"
    r"cast[ ._-]*(?:talk|comment)|off[ ._-]*vocal|wallpapers?|scans?|staff[ ._-]*roll)(?![a-z])"
    r"|ノン(?:クレジット|テロップ)|オープニング|エンディング|インタビュー|"
    r"オーディオコメンタリー|キャストトーク|舞台挨拶|座談会|ダイジェスト映像|"
    r"特典音[乐樂]|声优访谈|片头曲|片尾曲|片頭曲|片尾曲|无字幕片[头尾]|广播剧|廣播劇|制作花絮|製作花絮|分镜稿|"
    r"宣[傳传]片|[预預予]告(?:片|編|篇|映像)?|特[报報]|无字片[头尾]|[片卷][头頭尾]曲|"
    r"番[组組]宣[传伝]|番宣|[声聲][优優](?:[访訪][谈談]|[见見]面会)|制作秘[话話]|製作秘話|"
    r"特典[图圖]片|[设設]定[资資]料集|アフレコ|メイキング|ロケハン|コメンタリー|"
    r"メニュー|プロモーション(?:映像|ビデオ)|スタッフトーク|イベント映像|"
    r"(?<![a-z])(?:tv[ ._-]*spots?|menu[ ._-]*(?:ova|oad)|voice[ ._-]*drama)(?![a-z])|"
    r"(?:^|\[)IV\d{2}(?:\]|$)|ミュージック(?:ビデオ|クリップ)|リリックビデオ|イラストギャラリー|"
    r"(?<![a-z])(?:behind.the.scenes?|eye[._ -]*catch|mini[._ -]*live|live[ ._-]*shooting|"
    r"nc(?:op|ed)v\d+|nc[._ -]*(?:ver|avant|[ab].part)|non[ ._-]*telop|lyric[ ._-]*video)(?![a-z])",
    re.I,
)
REAL = re.compile(
    r"未放送|未播|番外|[总總]集篇|[剧劇][场場]版|小[剧劇][场場]|特[别別]篇|外传|外傳|"
    r"(?<![a-z])(?:ova|oad|oav|oda|specials?|sp|movies?|mini[ ._-]*anime|prologue|recap|unaired)(?![a-z])|"
    r"s00e\d+|(?<!\d)\d{1,3}\.[1-9](?!\d)",
    re.I,
)
SIDE_DIR = re.compile(r"^(?:sps?|ovas?|oads?|specials?|番外篇?|特典|小剧场|剧场版|movies?)$", re.I)
PACK = re.compile(
    r"(?<![a-z])tv(?![a-z])|(?:\d+\s*[-~～]\s*\d+)|合集|全集|正片|全\d+[集话話]", re.I
)
END = re.compile(r"(?i)(?:[\s\[#_-]|^)(\d{1,3})[\s._\]-]*(?:end|fin|完结|完結)(?![a-z])")
YEAR = re.compile(r"(?<!\d)((?:19|20)\d\d)(?!\d|[px])", re.I)
_SIDE = re.compile(
    r"(?<![a-z])(?:sps?|ovas?|oads?|oavs?|odas?|specials?|extras?|movies?|films?|gaiden|"
    r"gekijou?ban|mini[ ._-]*gekijou?|eiga|unaired|side[ ._-]*story)(?![a-z])|剧场|劇場|映画|电影|電影|"
    r"特典|番外|未公开|未公開|未[播放]|外[传傳伝]|特[别別][篇編编]|小[剧劇][场場]|[总總]集|短篇",
    re.I,
)
_TV_DIR = re.compile(
    r"(?<![a-z])(?:tv|tvseries|season[ ._-]*[1-9]\d?|s0*[1-9]\d?)(?![a-z])|"
    r"第[零一二三四五六七八九十百\d]+[季期]|正片|本編|正篇",
    re.I,
)
_TV_FILE = re.compile(r"(?i)(?<![a-z])s0*([1-9]\d?)e0*(\d{1,3})(?!\d)")
_SPECIAL_SONG = re.compile(
    r"(?i)(?:^|\[)special[ ._-]+(?:theme[ ._-]+song|ed|op|ending|opening)(?:\]|$)"
)
_RELEASE_TAG = re.compile(
    r"(?i)(?<![a-z0-9])(?:dvd(?:rip)?|mp4|mkv|cn|sub(?:titles?)?|atmos|"
    r"hdr10\+?|ddp?(?:[257]\.[01])?|dts[.-]?hd|truehd|(?:aac|flac)[257]\.[01]|"
    r"(?:sup|ass|aac|flac|srt|pgs)(?:x\d+)?|[257]\.1ch|[23]d|hd|sdr|thd|uhdrip|chap|"
    r"\d[a-z]?aac|ma10p|amzn|full.hd|main10p|bd1080p|804p|[a-z]?hdr)(?![a-z0-9])|"
    r"日本語字幕|中日字幕|简繁字幕|(?:^|[\[ _])字幕(?=$|[\] _])"
)
_NUM_RANGE = re.compile(r"(?<!\d)(\d{1,3})\s*[-~～–至]\s*(\d{1,3})(?!\d)")
_EP = re.compile(
    r"(?i)(?:^|[\s\[【(_#.-])(?:ep?(?:isode)?[ ._-]*)?(\d{1,3})(?:v[1-9])?"
    r"(?=$|[\s\]】)[(_#.-])|第\s*(\d{1,3})\s*[话話集]"
)


def _number(text, original, epnum):
    n = epnum(original)
    if n:
        return n
    if m := _TV_FILE.search(text):
        return int(m[2])
    reduced = releases._TECH.sub(" ", text)
    nums = [int(a or b) for a, b in _EP.findall(reduced)]
    return nums[0] if len(nums) == 1 and 0 < nums[0] < 480 else None


def _mixed_tv(path):
    """Find the nearest explicit TV run. Never inherit a mixed parent into an OVA folder."""
    for part in reversed(unicodedata.normalize("NFKC", path).split("/")):
        side = _SIDE.search(part)
        marker = _TV_DIR.search(part)
        # The range before "+ SP" is the normal run. "OVA 01-03" puts the
        # range after the marker and therefore cannot satisfy this rule.
        if side and (
            span := re.search(
                r"(?i)(?:(?<!\d)(\d{1,3})\s*[-~～–至]\s*(\d{1,3})|全(\d{1,3})[话話集])\s*(?:fin|end|完)?\s*[+＋&]\s*$",
                part[: side.start()],
            )
        ):
            start, end = int(span[1] or 1), int(span[2] or span[3])
            if 0 < start <= end:
                return start, end
        if side and not marker:
            return None
        if marker:
            if side and (side.start() < marker.start() or _NUM_RANGE.search(part[side.end() :])):
                return None
            zone = part[: side.start()] if side else part
            span = _NUM_RANGE.search(zone)
            if span:
                start, end = map(int, span.groups())
                if start <= end:
                    return start, end
            return 1, 3000
    return None


NOTE = {
    "身份待核对": "原作缺少唯一的平台身份",
    "平台编号待核对": "平台编号不完整，或作品类型与编号不一致",
    "分季编号待核对": "平台季号与目录季号不一致",
    "分篇待核对": "同一季已有分篇，需要确认分界集数",
    "同名版本待核对": "多个版本共用同一平台编号",
    "平台资料冲突": "作品编号或平台资料校验未通过",
}


def hydrate(selected, bg):
    """Weekly additions may contain only sn/format until the next metadata refresh."""
    result = {}
    for key, q in selected.items():
        if not key.isdigit():
            continue
        # An explicitly empty AniList id can be a deliberate split-season override.
        if "route" not in q:
            item = bg.get(int(key))
            if not item or not item.get("al") or not item.get("route"):
                continue
            q = dict(item, sn=q.get("sn") or item.get("sn"))
        result[key] = q
    return result


def note(pending, owner, sn, code, path, typ, files):
    key = (owner, sn, LABEL[typ] + (" " if typ == "OVA" else "") + "待核对")
    pending[key].append((code, path, typ, files))
    return key


def identity(pending, code, snapshot, kind, fmt):
    """No owner means display only. Keep each share's provenance, even without episode numbers."""
    key = ("", 0, "身份待核对")
    rows = pending.setdefault(key, [])
    for path, entries in snapshot.get("folders", {}).items():
        parts = {}
        for name, size in entries:
            if size and size > 0 and kind(name):
                parts.setdefault(fmt(path + " " + name), []).append((name, size))
        for typ, files in parts.items():
            rows.append((code, path, typ, files))
    return key


def clean_units(rows, epnum):
    """A mixed folder's '+SP' does not turn its normal numbered TV run into specials."""
    for code, path, typ, files in rows:
        if typ == "TV":
            yield code, path, typ, files
            continue
        span = _mixed_tv(path)
        plain = []
        keep = []
        for name, size in files:
            text = unicodedata.normalize("NFKC", name.rsplit(".", 1)[0])
            protected = REAL.search(text) or _SIDE.search(text)
            other = _SPECIAL_SONG.sub(" ", text)
            if other != text and not (REAL.search(other) or _SIDE.search(other)):
                continue
            if AUX.search(text) and not protected:
                continue
            no = None
            if not protected and extras.VIDEO.search(name):
                no = _number(text, name, epnum)
                if not no and (tail := END.search(text)):
                    no = int(tail[1])
            if no and span and span[0] <= no <= span[1]:
                plain.append((no, name, size))
            else:
                keep.append((name, size))
        nums = sorted({n for n, _, _ in plain})
        regular = (
            len(nums) >= 3
            and nums[-1] - nums[0] + 1 == len(nums)
            and (
                nums[0] == span[0]
                or (span[1] < 3000 and nums[-1] == span[1])
                or all(_TV_FILE.search(n) for _, n, _ in plain)
            )
        )
        if not regular:
            keep.extend((n, size) for _, n, size in plain)
        if keep:
            yield code, path, typ, keep


def already_known(q, typ, name, path, norm, al, infos):
    """Recognize a source for its own catalog movie/OVA. Do not add a new binding."""
    fmt = al.get(str(q.get("al")), {}).get("fmt")
    if fmt != typ or typ == "TV" or not q.get("route") or not extras.VIDEO.search(name):
        return False
    if typ == "MOVIE" and not re.fullmatch(r"movie/[1-9]\d*", q["route"]):
        return False
    if typ == "MOVIE" and (
        extras.OVA.search(name) or extras.SPECIAL.search(name) or _TV_FILE.search(name)
    ):
        return False
    if any(s in name for s in ("未放送", "未播", "未公開", "未公开")):
        return False
    if typ != "MOVIE":
        if infos.get(q.get("al"), {}).get("episodes") != 1:
            return False
        if extras.MOVIE.search(name) or _TV_FILE.search(name):
            return False
        if not (
            extras.OVA.search(name)
            or extras.SPECIAL.search(name)
            or (
                extras.OVA.search(path.rsplit("/", 1)[-1])
                and typ == "OVA"
                and not extras.MULTI.search(path.rsplit("/", 1)[-1])
            )
        ):
            return False
        if sn := extras.S00.search(name):
            if not q["route"].endswith("/season/0/episode/" + str(int(sn[1]))):
                return False

    def canon(v):
        return norm(releases._FORMAT.sub(" ", unicodedata.normalize("NFKC", v)))

    titles = infos.get(q.get("al"), {}).get("title") or {}
    labels = [*releases._titles(q), *titles.values(), al.get(str(q.get("al")), {}).get("name")]
    aliases = {canon(v.split("|")[-1]) for v in labels if isinstance(v, str) and v}
    aliases = {v for v in aliases if releases._strong(v)}
    if not aliases:
        return False
    for label in releases._file_words(name):
        label = _RELEASE_TAG.sub(" ", label)
        if typ == "MOVIE":
            label = label.replace("[全集]", "")
        label = re.sub(r"(?i)\bmain(?:\s+movie)?\b|(?:^|[\s._\[])v[2-9](?=\W|$)", " ", label)
        dates = YEAR.findall(label)
        if dates and any(d != (q.get("date") or "")[:4] for d in dates):
            continue
        word = canon(YEAR.sub(" ", label))
        if word in aliases or any(
            word.startswith(a) and word[len(a) :] in aliases for a in aliases
        ):
            return True
        leaf = path.rsplit("/", 1)[-1]
        if (
            typ == "MOVIE"
            and not word
            and not extras.MULTI.search(leaf)
            and not any(y != (q.get("date") or "")[:4] for y in YEAR.findall(leaf))
            and canon(leaf) in aliases
        ):
            return True
    return False


def known_season(parent, sn, files, works, infos, al, epnum, norm):
    """Only an already indexed, unsplit TMDB season with a matching title and full range."""
    if not sn:
        return False
    root = (parent.get("route") or "").split("/season/")[0]
    if not root.startswith("tv/"):
        return False
    route = root + "/season/" + str(sn)
    choices = []
    for q in works.values():
        r = q.get("route") or ""
        if r.startswith(route + "/episode/"):
            return False
        if r == route or sn == 1 and r == root and (q.get("sn") or 1) == 1:
            if al.get(str(q.get("al")), {}).get("fmt") in ("TV", "ONA", "TV_SHORT", "WEB"):
                choices.append(q)
    if len(choices) != 1:
        return False
    q = choices[0]
    count = infos.get(q["al"], {}).get("episodes")
    if not count or count < 2 or not files:
        return False
    if any(not extras.VIDEO.search(n) or REAL.search(n) or _SIDE.search(n) for n, _ in files):
        return False
    nums = {_number(n.rsplit(".", 1)[0], n, epnum) for n, _ in files}
    prior = []
    if nums != set(range(1, count + 1)):
        if not 2 <= sn <= 99:
            return False
        offset = 0
        for season in range(1, sn):
            prefix = root + "/season/" + str(season)
            choices = []
            for earlier in works.values():
                r = earlier.get("route") or ""
                if r.startswith(prefix + "/episode/"):
                    return False
                if r == prefix or (season == 1 and r == root and (earlier.get("sn") or 1) == 1):
                    if al.get(str(earlier.get("al")), {}).get("fmt") in (
                        "TV",
                        "TV_SHORT",
                        "ONA",
                        "WEB",
                    ):
                        choices.append(earlier)
            if len(choices) != 1:
                return False
            length = infos.get(choices[0]["al"], {}).get("episodes")
            if not length:
                return False
            offset += length
            prior.extend(releases._titles(choices[0]))
        if nums != set(range(offset + 1, offset + count + 1)):
            return False
    labels = releases._titles(q) + list((infos[q["al"]].get("title") or {}).values()) + prior
    names = {norm(t) for t in labels if t}
    names = {t for t in names if releases._strong(t)}
    for n, _ in files:
        if any(int(season) != sn for season, _ in _TV_FILE.findall(n)):
            return False

        def matches(word):
            reduced = _TV_FILE.sub(" ", word)
            if reduced == word:
                reduced = END.sub(" ", word)
            if reduced == word:
                tokens = list(_EP.finditer(word))
                if not tokens:
                    return False
                tail = tokens[-1]
                reduced = word[: tail.start()] + " " + word[tail.end() :]
            return norm(reduced) in names

        if not any(matches(s) for s in releases._file_words(n)):
            return False
    return True


def explain(key, rows, partial=False):
    owner, sn, reason = key
    kinds = {t for _, _, t, _ in rows}
    category = (
        LABEL[next(iter(kinds))]
        if len(kinds) == 1
        else "季度"
        if "分季" in reason or "分篇" in reason
        else "其他"
    )
    if reason in NOTE:
        return dict(category=category, detail=NOTE[reason])
    files = [n for *_, group in rows for n, z in group]
    archives = sum(bool(re.search(r"(?i)\.(?:zip|exe|rar|7z|ddrt\.jpg)$", n)) for n in files)
    videos = len(files) - archives
    counts = "、".join(
        v
        for v in [
            f"{videos} 个候选视频" if videos else "",
            f"{archives} 个压缩包" if archives else "",
        ]
        if v
    )
    if partial:
        cause, why = "目录未读完", "将在下次巡检复查"
    elif archives and not videos:
        cause, why = "仅有压缩包", "无法从目录确认内容"
    elif category == "季度":
        cause, why = "季集范围不明", "分季或分篇与平台记录无法唯一对应"
    elif not any(REAL.search(n) or extras.MOVIE.search(n) for n in files):
        cause, why = "仅目录有标记", "文件名缺少独立作品信息"
    elif category == "剧场版":
        cause, why = "电影版本不明", "无法确定唯一的电影标题与平台编号"
    else:
        cause, why = "特别篇编号不明", "缺少唯一的特别篇集号或独立作品编号"
    return dict(category=category, cause=cause, detail="，".join(filter(None, [counts, why])))


def refine(
    review,
    pending,
    snapshots,
    pools,
    selected,
    bg,
    films,
    graph,
    found,
    meta,
    M,
    S,
    infos,
    al,
    epnum,
):
    # A film match in a mixed folder does not resolve its neighbouring files.
    review.update(k for k in pending if k[2] != "季度待核对")
    partial = {
        k for k in review if any(snapshots[c].get("partial") for c, *_ in pending.get(k, []))
    }
    cleaned = {
        k: pending.get(k, [])
        if k in partial or not k[0]
        else list(clean_units(pending.get(k, []), epnum))
        for k in sorted(review)
    }
    releases.attach(
        {k: rows for k, rows in cleaned.items() if rows and k not in partial and k[2] not in NOTE},
        pools,
        selected,
        bg,
        films,
        graph,
        found,
        meta,
        M,
        S,
    )
    return cleaned, partial


def case_id(key):
    owner, sn, reason = key
    raw = f"review-v1\0{owner}\0{int(sn or 0)}\0{reason}"
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def _candidates(options, detail, kinds, sn):
    """Suggestions and related subjects are choices only, never verified bindings."""
    hints = {p["aid"]: p for p in detail.get("suggestions", []) if p.get("aid")}
    order = {a: i for i, a in enumerate(hints)}
    choices = []
    for c in options:
        aid = c["aid"]
        title = ai.public_title(c.get("title"))
        if not title or not aid or c.get("ambiguous"):
            continue
        route = c.get("route") or ""
        if not re.fullmatch(
            r"(?:movie/[1-9]\d*|tv/[1-9]\d*(?:/season/\d+(?:/episode/\d+)?)?)", route
        ):
            route = ""
        typ = c["typ"]
        if route.startswith("movie/"):
            typ = "MOVIE"
        elif typ == "TV_SHORT" and "TV" not in kinds:
            typ = "SPECIAL"
        elif typ in ai.TV:
            typ = "TV"
        hint = hints.get(aid, {})
        if not hint:
            if typ == "TV" and ("TV" not in kinds or sn and c.get("season") != sn):
                continue
            if typ != "TV" and kinds == {"TV"}:
                continue
        bg = int(c.get("bg") or 0)
        ident = bg or extras.LOCAL_BASE + aid
        item = dict(
            id=str(ident),
            title=title,
            type=typ,
            year=c.get("year") or 0,
            episodes=c.get("episodes") or 0,
            al=aid,
            mal=c.get("mal") or c.get("relatedMal"),
            route=route,
            basis=hint.get("basis")
            or ("原作品" if c.get("own") else "同系列" if c.get("direct") else "关联作品"),
            level=hint.get("level", "related"),
        )
        if 0 < bg < extras.LOCAL_BASE:
            item["bg"] = bg
        priority = (order.get(aid, 4), typ not in kinds, not c.get("direct"), not route, aid)
        choices.append((priority, item))
    return [item for _, item in sorted(choices, key=lambda row: row[0])[:40]]


def _evidence(key, detail, rows, partial, proofs, options, epnum):
    owner, sn, reason = key
    kinds = set()
    files = {}
    for code, path, typ, group in rows:
        for name, size in group:
            fp = extras.fp(path, name, size)
            if (code, fp) in proofs:
                continue
            kind = next(iter(ai.file_kinds([(code, path, typ, [(name, size)])])))
            kinds.add(kind)
            item = dict(code=code, fp=fp, path=path, name=name, size=size)
            if kind != "MOVIE" and extras.VIDEO.search(name) and not re.search(r"\d+\.\d+", name):
                m = extras.S00.search(name)
                n = int(m[1]) if m else ai.marked_no(name) or epnum(name)
                if isinstance(n, int) and 0 < n < 10000:
                    item["episode"] = n
            files[code, fp] = item
    fallback = next((t for t, v in LABEL.items() if v == detail.get("category")), "TV")
    return dict(
        owner=str(owner),
        season=int(sn or 0),
        reason=reason,
        partial=partial,
        type=next(iter(kinds)) if len(kinds) == 1 else fallback,
        files=list(files.values()),
        candidates=_candidates(options, detail, kinds, sn)
        if files and owner and not partial
        else [],
    )


def finish(review, cleaned, partial, found, selected, meta, M, infos, al, epnum, options=None):
    proofs = {(c, f) for r in found.values() for c, z in r["refs"].items() for f in z["files"]}
    totals = dict(raw=len(review), filtered=0, matched=0)
    details = []
    remaining = []
    works = {**selected, **meta}
    groups = {}
    for key in sorted(review):
        owner, sn, reason = key
        rows = cleaned.get(key)
        if rows == [] and reason not in NOTE and key not in partial:
            totals["filtered"] += 1
            continue
        parent = selected.get(owner, {})
        rest = []
        for code, path, typ, files in rows or []:
            if key not in partial and reason not in NOTE:
                if typ == "TV" and known_season(parent, sn, files, works, infos, al, epnum, M.norm):
                    continue
                files = [
                    (n, z)
                    for n, z in files
                    if (code, extras.fp(path, n, z)) not in proofs
                    and not already_known(parent, typ, n, path, M.norm, al, infos)
                ]
            if files:
                rest.append((code, path, typ, files))
        if rows and not rest:
            totals["matched"] += 1
            continue
        remaining.append(key)
        details.append(explain(key, rest, key in partial))
        if rest and key not in partial and owner:
            groups[key] = rest
    if options is not None:
        unresolved = {}
        totals.update(
            ai.assist(remaining, details, groups, options, M.norm, works, unresolved=unresolved)
        )
        groups = unresolved
        totals["matched"] += totals["aiResolved"]
    evidence = {
        case_id(key): _evidence(
            key,
            detail,
            cleaned.get(key, []) if key in partial or not key[0] else groups.get(key, []),
            key in partial,
            proofs,
            (options or {}).get(key[0], []),
            epnum,
        )
        for key, detail in zip(remaining, details)
    }
    return remaining, dict(reviewStats=totals, reviewDetails=details, reviewEvidence=evidence)


def public(a):
    details = a.get("reviewDetails", [])
    rows = []
    for i, (key, sn, reason) in enumerate(a.get("review", [])):
        extra = details[i] if i < len(details) else {}
        rows.append(
            dict(
                id=int(key) if key.isdigit() else 0,
                caseId=case_id((key, sn, reason)),
                season=sn,
                reason=extra.get("cause", reason),
                category=extra.get("category", ""),
                detail=extra.get("detail", ""),
                aiNote=extra.get("aiNote", ""),
                suggestions=[
                    {k: x[k] for k in ("title", "year", "type", "level", "basis")}
                    for x in extra.get("suggestions", [])[:3]
                    if ai.public_title(x.get("title"))
                ],
            )
        )
    stats = a.get("reviewStats", {})
    matched = int(stats.get("matched", 0))
    filtered = int(stats.get("filtered", 0))
    return rows, dict(
        raw=len(rows) + matched + filtered,
        matched=matched,
        filtered=filtered,
        **{k: int(stats[k]) for k in ("aiChecked", "aiSuggested", "aiResolved") if k in stats},
    )

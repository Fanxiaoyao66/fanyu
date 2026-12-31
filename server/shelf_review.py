"""Reconcile discovery groups against existing works and per-file evidence.

Only the category, counts and fixed explanations enter the public catalog. A group
stays open if even one unexplained file remains. This module never queues a job.
"""

import re
import unicodedata

import shelf_companions as extras
import shelf_release_match as releases

LABEL = {"TV": "季度", "OVA": "OVA", "SPECIAL": "特别篇", "MOVIE": "剧场版"}
AUX = re.compile(
    r"(?<![a-z])(?:nc[ ._-]*)?(?:op|ed|opening|ending|endcard|opning|credit[s]?|"
    r"commentary|audio[ ._-]*(?:drama|commentary)|interview|soundtrack|ost|"
    r"story[ ._-]*board|music[ ._-]*video|making[ ._-]*of|teaser|trailers?|"
    r"commercials?|promotional[ ._-]*video|promo|disc[ ._-]*menu|creditless|"
    r"clean[ ._-]*(?:op|ed)|textless|picture[ ._-]*gallery|radio|talk[ ._-]*show)(?![a-z])"
    r"|ノン(?:クレジット|テロップ)|オープニング|エンディング|インタビュー|"
    r"オーディオコメンタリー|キャストトーク|舞台挨拶|座談会|ダイジェスト映像|"
    r"特典音[乐樂]|声优访谈|片头曲|片尾曲|片頭曲|片尾曲|无字幕片[头尾]|广播剧|廣播劇|制作花絮|製作花絮|分镜稿",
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


def clean_units(rows, epnum):
    """A mixed folder's '+SP' does not turn its normal numbered TV run into specials."""
    for code, path, typ, files in rows:
        if typ == "TV":
            yield code, path, typ, files
            continue
        folder = path.rsplit("/", 1)[-1]
        plain = []
        keep = []
        for name, size in files:
            text = unicodedata.normalize("NFKC", name.rsplit(".", 1)[0])
            if AUX.search(text) and not REAL.search(text):
                continue
            no = None
            if not REAL.search(text) and not extras.MOVIE.search(text):
                no = epnum(name)
                if not no and (tail := END.search(text)):
                    no = int(tail[1])
            if no:
                plain.append((no, name, size))
            else:
                keep.append((name, size))
        nums = sorted({n for n, _, _ in plain})
        regular = (
            len(nums) >= 3
            and nums[-1] - nums[0] + 1 == len(nums)
            and not SIDE_DIR.fullmatch(folder.strip("[]【】 _-"))
            and (PACK.search(folder) or not REAL.search(folder))
            and not re.search(
                r"(?i)(?:sp|ova|oad|specials?|movies?|番外|特典)[ \[._-]*0*1\s*[-~～]", folder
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
    if typ == "MOVIE" and (extras.OVA.search(name) or extras.SPECIAL.search(name)):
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
        label = re.sub(r"(?i)\bmain(?:\s+movie)?\b|(?:^|[\s._\[])v[2-9](?=\W|$)", " ", label)
        dates = YEAR.findall(label)
        if dates and any(d != (q.get("date") or "")[:4] for d in dates):
            continue
        word = canon(YEAR.sub(" ", label))
        if word in aliases or any(
            word.startswith(a) and word[len(a) :] in aliases for a in aliases
        ):
            return True
        if (
            typ == "MOVIE"
            and not word
            and not extras.MULTI.search(path.rsplit("/", 1)[-1])
            and any(a in canon(path.rsplit("/", 1)[-1]) for a in aliases)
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
    if not count or count < 2 or {epnum(n) for n, z in files} != set(range(1, count + 1)):
        return False
    names = {norm(t) for t in [q.get("cn"), q.get("jp"), *q.get("alias", [])] if t}
    names = {t for t in names if releases._strong(t)}
    return bool(names) and all(any(t in norm(n) for t in names) for n, z in files)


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
    cleaned = {k: list(clean_units(pending.get(k, []), epnum)) for k in sorted(review)}
    partial = {
        k for k in review if any(snapshots[c].get("partial") for c, *_ in pending.get(k, []))
    }
    releases.attach(
        {k: rows for k, rows in cleaned.items() if rows and k not in partial},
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


def finish(review, cleaned, partial, found, selected, meta, M, infos, al, epnum):
    proofs = {(c, f) for r in found.values() for c, z in r["refs"].items() for f in z["files"]}
    totals = dict(raw=len(review), filtered=0, matched=0)
    details = []
    remaining = []
    works = {**selected, **meta}
    for key in sorted(review):
        owner, sn, reason = key
        rows = cleaned.get(key)
        if rows == [] and reason not in NOTE and key not in partial:
            totals["filtered"] += 1
            continue
        parent = selected.get(owner, {})
        rest = []
        for code, path, typ, files in rows or []:
            if key not in partial:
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
    return remaining, dict(reviewStats=totals, reviewDetails=details)


def public(a):
    details = a.get("reviewDetails", [])
    rows = []
    for i, (key, sn, reason) in enumerate(a.get("review", [])):
        extra = details[i] if i < len(details) else {}
        rows.append(
            dict(
                id=int(key) if key.isdigit() else 0,
                season=sn,
                reason=extra.get("cause", reason),
                category=extra.get("category", ""),
                detail=extra.get("detail", ""),
            )
        )
    stats = a.get("reviewStats", {})
    matched = int(stats.get("matched", 0))
    filtered = int(stats.get("filtered", 0))
    return rows, dict(raw=len(rows) + matched + filtered, matched=matched, filtered=filtered)

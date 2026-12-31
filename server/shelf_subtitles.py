"""Conservative matching of plain-text sidecars from the selected Quark release."""

from collections import defaultdict
from functools import lru_cache
from pathlib import PurePosixPath
import re
import unicodedata
from urllib.parse import urlsplit

EXT = re.compile(r"\.(ass|srt|ssa|vtt)\Z", re.I)
MAX_SIZE = 16 * 1024**2
TRACK = re.compile(
    r"外挂|外掛|字幕|(?<![a-z])(?:subs?(?:titles?)?|chs|cht|zh[-_]?(?:cn|tw))(?![a-z])", re.I
)
SIMP = re.compile(
    r"简|簡|(?<![a-z])(?:sc|chs|scjp|gb(?:jp|2312)?|zh[._-]?(?:cn|hans))(?![a-z])", re.I
)
TRAD = re.compile(r"繁|(?<![a-z])(?:tc|cht|tcjp|big5|zh[._-]?(?:tw|hk|hant))(?![a-z])", re.I)
ZH = re.compile(r"中文|中字|双语|雙語|(?<![a-z])(?:zh|chi|zho|cmn|chinese)(?![a-z])", re.I)
FOREIGN = re.compile(
    r"(?<![a-z])(?:en|eng|english|jpn?|ja|japanese|ko|kor|ru|rus|fr|fre|es|spa|de|ger|it|ita|ara|th|vi|pt)(?![a-z])|日文字幕|日语字幕|英文字幕",
    re.I,
)
SIDE = re.compile(
    r"(?<![a-z])(?:SPs?|OVA|OAD|PV|OP|ED|NCED|NCOP|trailer|menus?|extras?|specials?|CM|bonus)\d*(?![a-z])|特典|花絮|预告|特別篇|特别篇",
    re.I,
)
GAIDEN = re.compile(r"(?<![a-z])gaiden(?![a-z])|外传|外傳", re.I)
FILM = re.compile(r"(?<![a-z])(?:the[. _-]+movie|movies?|gekijou?ban)(?![a-z])|剧场版|劇場版", re.I)
TECH = re.compile(
    r"(?i)(?<![a-z])(?:ma10p|(?:2|4|8)k|(?:1920|3840|1280)[×x]\d{3,4}|(?:480|720|1080|2160)[pi]?|full[ ._-]?hd|bd(?:rip)?|web[ ._-]?dl|blu[ ._-]?ray|[hx]\.?26[45]|av[1c]|hevc|10[ -]?bit|dovi(?:[ _-]?p[\d.]+)?|[sh]dr(?:10\+?)?|truehd|dts(?:hd)?|flac|aac|ass|subtitles?)(?![a-z])"
)
SN = re.compile(
    r"(?i)(?<![a-z0-9])s(?:eason[ ._-]*)?(\d{1,2})(?!\d)|第\s*([零一二三四五六七八九十两\d]{1,3})\s*[季期]"
)
SFX = re.compile(
    r"(?i)[ ._[-]+(?:chs(?:_jp)?|cht|sc|tc|scjp|tcjp|gb|big5|zh(?:[-_](?:cn|tw|hans|hant))?|chi|zho|cn|简(?:中|体|日)?|繁(?:中|體|日)?|中文|双语|雙語)[\] ]*$"
)
EP = re.compile(
    r"(?i)(?:(?<![a-z])ep?[ ._-]*|第\s*|\[|(?:^|[\s._-]))0*(\d{1,3})(?:v\d)?(?=\s*[\]. _-]*(?:$|话|話|集)|\]|\s*[话話集])(?:[话話集])?"
)
UNSAFE = re.compile(
    r"[\x00-\x1f]|(?:^|/)\.\.(?:/|$)|\\|https?[:：]|pan\.quark|密码|密碼|提取码|解压码|(?:pwd|passw(?:or)?d|cookie|token)\s*[:=]",
    re.I,
)
ID = re.compile(r"[a-zA-Z0-9_-]{1,160}")


def norm(s):
    return "".join(c for c in unicodedata.normalize("NFKC", s).casefold() if c.isalnum())


def seasons(s):
    values = set()
    for digits, number in SN.findall(s):
        number = digits or number
        if number.isdigit():
            values.add(int(number))
        else:
            chinese = dict(zip("零一二三四五六七八九", range(10)), 两=2)
            left, ten, right = number.partition("十")
            values.add(
                10 * chinese.get(left, 1) + chinese.get(right, 0) if ten else chinese.get(left, -1)
            )
    return values


@lru_cache(maxsize=8192)
def facts(name):
    raw = (
        unicodedata.normalize("NFKC", name.rsplit(".", 1)[0]).replace("【", "[").replace("】", "]")
    )
    while (shorter := SFX.sub("", raw)) != raw:
        raw = shorter
    stem = raw.casefold().strip()
    movie = bool(FILM.search(raw))
    season = seasons(raw)
    sn = next(iter(season)) if len(season) == 1 else -1 if season else None
    body = FILM.sub(" ", TECH.sub(" ", SN.sub(" ", raw)))
    body = re.sub(r"\[[ ._+-]*\]|\([ ._+-]*\)", " ", body)
    # Strip an uploader prefix only when an actual title would remain. Both
    # "[Group] Title" and "[Group][Title]" occur within the same release.
    group = ""
    first = re.match(r"^\[([^\]]{2,42})\]\s*", body)
    if first and norm(EP.sub(" ", body[first.end() :])):
        group = norm(first[1])
        body = body[first.end() :]
    # A numbered film title is part of its identity, not a TV episode.
    eps = {int(n) for n in EP.findall(body)} if not movie else set()
    no = next(iter(eps)) if len(eps) == 1 else -1 if eps else 0
    title = norm(EP.sub(" ", body) if eps else body)
    return stem, title, group, movie, sn, no


def language(text):
    return (
        "简中"
        if SIMP.search(text)
        else "繁中"
        if TRAD.search(text)
        else "中文"
        if ZH.search(text)
        else ""
    )


def location(v, sub):
    vp = PurePosixPath("/" + v["folderPath"].strip("/"))
    sp = PurePosixPath("/" + sub["path"].strip("/"))
    if str(v["folder"]) == str(sub["folder"]):
        return (3, "") if vp == sp else (0, "")
    if vp in sp.parents:
        distance, common = 2, vp
    elif vp.parent.name and vp.parent in sp.parents:
        distance, common = 1, vp.parent
    else:
        return 0, ""
    tail = sp.relative_to(common)
    if not 1 <= len(tail.parts) <= 3 or not TRACK.search(tail.parts[0]):
        return 0, ""
    return distance, str(tail)


def choose(x, v, d):
    if not v.get("folderPath") or UNSAFE.search(v["folderPath"]):
        return None
    stem, title, group, movie, sn, no = facts(v["name"])
    expected = sn if sn is not None else v.get("season")
    number = no or v.get("number")
    choices = []
    for sub in d.get("subtitles", []):
        if not isinstance(sub, dict):
            continue
        name = sub.get("name")
        if (
            not isinstance(name, str)
            or not EXT.search(name)
            or "/" in name
            or UNSAFE.search(name)
            or not isinstance(sub.get("path"), str)
            or UNSAFE.search(sub["path"])
            or type(sub.get("size")) is not int
            or not 0 < sub["size"] < MAX_SIZE
            or any(
                not ID.fullmatch(str(sub.get(k))) or sub.get(k) is None for k in ("fid", "folder")
            )
        ):
            continue
        distance, tail = location(v, sub)
        if not distance or SIDE.search(tail) or seasons(tail) - {expected}:
            continue
        if GAIDEN.search(tail) and not GAIDEN.search(v["name"]):
            continue
        tag = language(name)
        if not tag and FOREIGN.search(name):
            continue
        tag = tag or language(tail)
        if not tag and FOREIGN.search(tail):
            continue
        sub_stem, sub_title, sg, film, ss, ep = facts(name)
        exact = stem == sub_stem and bool(stem)
        if ss is not None and ss != expected:
            continue
        if (
            distance == 1
            and expected
            and expected > 1
            and ss is None
            and expected not in seasons(sub["path"])
        ):
            # A shared sibling directory may belong to a different season.
            continue
        if not exact:
            if SIDE.search(name) or SIDE.search(v["name"]) or movie != film:
                continue
            if x.get("movie"):
                if len(title) < 4 or title != sub_title or ep or ss is not None:
                    continue
                if not (movie and film or distance >= 2 or group and group == sg):
                    continue
            else:
                if (
                    x.get("verifiedExtra")
                    or v.get("season") == 0
                    or film
                    or ep <= 0
                    or ep != number
                ):
                    continue
                if sub_title and sub_title != title:
                    continue
                if distance == 1 and (not title or not sub_title):
                    continue
        rank = (
            int(exact),
            {"简中": 3, "中文": 2, "繁中": 1, "": 0}[tag],
            int(bool(title and title == sub_title)),
            int(bool(group and group == sg)),
            distance,
            int(name.lower().endswith(".ass")),
        )
        choices.append((rank, sub, tag))
    choices.sort(key=lambda item: item[0], reverse=True)
    if not choices or len(choices) > 1 and choices[0][0] == choices[1][0]:
        return None
    return choices[0][1:]


def hints(x, v, probe):
    picked = choose(x, v, probe)
    return ("外挂" + (picked[1] or "字幕")) if picked else ""


def valid_text(data, ext):
    """Reject error pages, binary payloads, and tracks with no timed text."""
    if (
        not isinstance(data, bytes)
        or not 0 < len(data) < MAX_SIZE
        or ext not in ("ass", "ssa", "srt", "vtt")
    ):
        return False
    encodings = (
        ("utf-16",)
        if data.startswith((b"\xff\xfe", b"\xfe\xff"))
        else ("utf-8-sig", "gb18030", "big5")
    )
    for encoding in encodings:
        try:
            text = data.decode(encoding).lstrip()
            break
        except UnicodeError:
            continue
    else:
        return False
    if (
        not text
        or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", text)
        or re.search(r"(?i)<(?:!doctype\s+html|html|head|body|script)\b", text)
    ):
        return False
    if ext in ("ass", "ssa"):
        events = re.search(r"(?im)^[ \t]*\[Events\][ \t]*\r?$", text)
        if not events:
            return False
        clock = r"\d{1,3}:[0-5]\d:[0-5]\d[.]\d{2,3}"
        return bool(
            re.search(
                rf"(?im)^[ \t]*Dialogue:[ \t]*[^,\r\n]*,[ \t]*{clock},[ \t]*{clock},[^\r\n]*\S",
                text[events.end() :],
            )
        )
    if ext == "vtt" and not re.match(r"WEBVTT(?:[ \t\r\n]|$)", text):
        return False
    clock = r"(?:\d{1,3}:)?[0-5]\d:[0-5]\d[.,]\d{3}"
    return bool(re.search(rf"(?m)^[ \t]*{clock}[ \t]*-->[ \t]*{clock}[^\r\n]*\r?\n[ \t]*\S", text))


def attach(x, published, qapi, addsub, run=""):
    if run:
        from shelf_cancel import Cancelled, check
    else:
        Cancelled = ()

        def check(_):
            pass

    check(run)
    from shelf_source import inspect_link
    import shelf_transfer as tr

    probes = {}
    groups = defaultdict(list)
    for path, v in published.values():
        check(run)
        link = v["link"]
        try:
            if link not in probes:
                probes[link] = inspect_link(link)
            check(run)
            selected = choose(x, v, probes[link])
            if selected:
                sub, tag = selected
                groups[link, sub["folder"]].append((path, sub, tag))
        except Cancelled:
            raise
        except Exception:
            check(run)
            tr.metric(dict(kind="subtitles", ok=False))
    for (link, folder), entries in groups.items():
        for i in range(0, len(entries), 16):
            check(run)
            chunk = entries[i : i + 16]
            try:
                batch = {
                    str(sub["fid"]): [sub["fid"], sub["name"], sub["size"]] for _, sub, _ in chunk
                }
                saved = qapi(
                    "shelf-pick",
                    body=dict(
                        purpose="subtitle", link=link, folder=folder, files=list(batch.values())
                    ),
                )
            except Cancelled:
                raise
            except Exception:
                check(run)
                tr.metric(dict(kind="subtitles", ok=False))
                continue
            for path, sub, tag in chunk:
                check(run)
                try:
                    item = saved[str(sub["fid"])]
                    if item["size"] != sub["size"]:
                        continue
                    fid = str(item["fid"])
                    if not re.fullmatch("[a-zA-Z0-9_-]+", fid):
                        continue
                    urls = qapi("urls", fid, timeout=55)
                    check(run)
                    url = urls["urls"][fid]
                    parsed = urlsplit(url)
                    if (
                        parsed.scheme != "https"
                        or not parsed.hostname
                        or parsed.username is not None
                        or parsed.password is not None
                        or re.search(r"[\x00-\x20\\]", url)
                    ):
                        continue
                    track = dict(
                        url=url,
                        cookie=urls["cookie"] + "; " + urls.get("dlcookies", {}).get(fid, ""),
                        ext=EXT.search(sub["name"])[1].lower(),
                        size=sub["size"],
                        lang=tag,
                    )
                    ok = addsub(track, path, run=run) if run else addsub(track, path)
                    tr.metric(dict(kind="subtitles", ok=bool(ok)))
                except Cancelled:
                    raise
                except Exception:
                    check(run)
                    tr.metric(dict(kind="subtitles", ok=False))
    check(run)

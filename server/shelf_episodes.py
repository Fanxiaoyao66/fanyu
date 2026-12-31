"""Map source numbers to logical episode numbers and to an existing library layout."""

from shelf_jobs import *
import time, os, hashlib, collections
from link_audit import inventory_units, episode, season_hints

VIDEO = re.compile(r"\.(?:mp4|mkv|avi|mov|ts|m4v|webm)$", re.I)
EXTRA = re.compile(
    r"(\d+\.\d+\]|\b(?:NCOP|NCED|SPs?|Extra[s]?|PV|MV|Trailer|Menu|OAD|OVA|Preview|CM|BONUS|SAMPLE|SPECIAL)\d*\b|花絮|特典|预告|小剧场)",
    re.I,
)


def epnum(name):
    s = Path(name).stem
    if EXTRA.search(s) or re.search(r"(?i)(?:\bE| - |\[)\d{1,3}\.\d(?:\D|$)", s):
        return None
    if re.fullmatch(r"\s*\d{1,3}\s*", s):
        return int(s)
    if re.search(r"\[\d+\s*[-~]\s*\d+\]", s):
        return None
    return episode(name)


def disk(path, sn):
    if not path.is_dir():
        return {}
    d = {}
    for p in path.iterdir():
        if not VIDEO.search(p.name) or not p.is_file() or p.stat().st_size < 1:
            continue
        m = re.search(r"(?i)S(\d+)E(\d+)(?!\d)", p.name)
        if m and int(m[1]) == sn:
            d[int(m[2])] = p
        elif p.stem.isdigit() and len(p.stem) <= 3:
            d[int(p.stem)] = p
    return d


def layout(x, l):
    link, name, sn = target(x)
    if sn is None:
        return link, name, None, 0, None
    actual = l.get("folder", "")
    if x.get("manualConfirmed") and (
        (actual and actual != name) or l.get("season", sn) != sn or l.get("offset", 0) != 0
    ):
        raise ValueError("人工确认的目标目录或季集编号与媒体库不符")
    if (
        actual
        and actual not in (".", "..")
        and "/" not in actual
        and "\\" not in actual
        and (TV / actual).is_dir()
    ):
        if name != actual and (TV / name).is_dir():
            raise ValueError("已有两个相近目录，需核对")
        name = actual
    destsn = int(l.get("season") or sn)
    if sn == 0 and destsn != 0 or sn != 0 and not 1 <= destsn <= 999:
        raise ValueError("目标季度待核对")
    ensure_allowed(name, destsn, link)
    root = TV / name
    p = root / ("Season %02d" % destsn)
    if root.is_symlink() or p.is_symlink() or p.resolve().parent.parent != TV.resolve():
        raise ValueError("不支持该媒体目录")
    offset = int(l.get("offset", 0))
    if x.get("manualConfirmed"):
        offset = 0
    elif sn == 0:
        offset = x["first"] - 1
        if l.get("offset", offset) != offset:
            raise ValueError("特别篇集号与媒体库冲突")
    elif not l and x["sn"] > 1 and x["first"] > 1:
        offset = x["first"] - 1
    return link, name, destsn, offset, p


def missing(x, l):
    if x["movie"]:
        return []
    total = int(l.get("planned") or x.get("ep") or 0)
    have = {v[0] for v in l.get("episodes", [])} | set(l.get("disk", []))
    if x.get("manualConfirmed"):
        return sorted(set(x["manualEpisodes"]) - have)
    end = total if x["st"] == "FINISHED" else max(have, default=0)
    return sorted(set(range(1, min(end, 3000) + 1)) - have)


def enrich(idx, view):
    for k, l in view["library"].items():
        if k not in idx or l.get("movie"):
            continue
        x = idx[k]
        try:
            _, _, sn, off, p = layout(x, l)
            if x.get("manualConfirmed"):
                physical = set(disk(p, sn)).intersection(x["manualEpisodes"])
            else:
                physical = {
                    n - off
                    for n in disk(p, sn)
                    if n > off
                    and (sn != 0 or n == off + 1)
                    and (not l.get("planned") or n - off <= l["planned"])
                }
            if p.exists() and physical:
                l["disk"] = sorted(physical)
            if not p.is_dir() and l.get("episodes"):
                view["blocked"][k] = "媒体目录与 Jellyfin 路径不一致"
        except (OSError, ValueError):
            view["blocked"].setdefault(k, "已有目录或季号需核对")
        if l.get("mixed"):
            view["blocked"][k] = "季内与累计编号混用，需核对"
            l["missing"] = []
        else:
            l["missing"] = missing(x, l)


def score(blob, quality="auto", group=""):
    b = blob.lower()
    pts = 0
    high = bool(re.search("2160|4k|uhd", b))
    full = "1080" in b
    pts += (
        (50 if quality == "1080" else 26)
        if full and not high
        else (42 if quality != "1080" else 12)
        if high
        else 5
    )
    if quality == "4k" and high:
        pts += 18
    if re.search("简|简繁|chs|gb_?jp|scjp|简体", b):
        pts += 12
    if re.search("内封|内嵌|双语|scjp|chs_jp", b):
        pts += 6
    if re.search("bd.?rip|blue?ray|bdrip", b):
        pts += 5
    if re.search("x265|h265|hevc|10.?bit", b):
        pts += 4
    if group and norm(group) in norm(b):
        pts += 150
    return pts


def offsets(x):
    prior = x.get("tm_seasons", {})
    sn = x["season"]
    offsets = {x["first"] - 1} if x["first"] > 1 else set()
    if sn > 1 and all(prior.get(j) for j in range(1, sn)):
        offsets.add(sum(prior[j] for j in range(1, sn)))
    return offsets


def candidates(x, probe, quality="auto", group="", pin="", extra=False):
    if not probe.get("scan_complete") or probe.get("error"):
        raise ValueError("无法完整读取分享")
    # Audit both media families separately. The shared tracker normally picks videos OR archives.
    units = []
    for kind in ("video", "archive"):
        subset = [
            dict(f, files=[v for v in f["files"] if v.get("kind") == kind])
            for f in probe["folders"]
        ]
        part, _ = inventory_units(dict(probe, folders=subset))
        units.extend(part)
    expected = x.get("ep") or 0
    sn = x["season"]
    valid = []
    offsets0 = offsets(x)
    seasons = {s for s in x.get("tm_seasons", {}) if s > 0}
    for u in units:
        f = u["folder"]
        path = f["path"]
        files = f["files"]
        if u["season"] and u["season"] != sn:
            continue
        if not files or EXTRA.search(path):
            continue
        keep = []
        for v in files:
            if not v.get("size") or v.get("kind") not in ("archive", "video"):
                continue
            if extra and not matches_title(x, path, v["name"]):
                continue
            n = epnum(v["name"])
            if not n or n > 3000:
                continue
            if season_hints(v["name"]) - set([sn]):
                continue
            if v["kind"] == "video" and not VIDEO.search(v["name"]):
                continue
            keep.append((n, v))
        if not keep:
            continue
        nums = {n for n, _ in keep}
        offset = 0
        possible = [
            a
            for a in offsets0
            if a and min(nums) > a and (not expected or max(nums) <= a + expected)
        ]
        if possible and (
            min(nums) > expected or not expected or x["first"] > 1 and min(nums) == x["first"]
        ):
            if len(possible) != 1:
                continue
            offset = possible[0]
        if u["season"] is None:
            single = sn == 1 and (seasons == {1} or extra and not seasons) and x["first"] == 1
            if extra and not single and not offset:
                # A release often indicates S02 in the file or the root folder only.
                explicit = season_hints(path.split("/")[-1]) or season_hints(path.split("/")[0])
                single = explicit == {sn} and all(
                    not season_hints(v["name"]) - {sn} for _, v in keep
                )
            exactrange = (
                offset and expected and nums == set(range(offset + 1, offset + expected + 1))
            )
            if not single and not exactrange:
                continue
            if (
                not single
                and sn > 1
                and any(
                    v["season"] == sn
                    and v["folder"]["fid"] == f["fid"]
                    and v["folder"]["kind"] == f["kind"]
                    for v in units
                )
            ):
                continue
        if (
            expected
            and len([n for n in nums if n - offset > expected])
            and sn == 1
            and x.get("end")
            and not u["season"]
            and x["first"] != 1
        ):
            continue
        release = hashlib.sha256((str(f["fid"]) + "|" + path).encode()).hexdigest()[:12]
        # Keep distinct releases inside the same directory; rank the actual file, not a sample.
        count = len({n for n, v in keep if n > offset and (not expected or n - offset <= expected)})
        for n, v in keep:
            logical = n - offset
            if logical < 1 or (expected and logical > expected) or "B Part" in v["name"]:
                continue
            blob = path.split("/")[-1] + " " + v["name"]
            rank = (
                score(blob, quality, group)
                + (28 if release == pin else 0)
                + (3 if not offset else 0)
            )
            valid.append(
                dict(
                    v,
                    logical=logical,
                    number=n,
                    folder=str(f["fid"]),
                    release=release,
                    rank=(int(v["kind"] == "video"), rank, count, v["size"]),
                    label=path.split("/")[-1][:112] or v["name"][:112],
                )
            )
    out = collections.defaultdict(list)
    for v in valid:
        out[v["logical"]].append(v)
    return {n: sorted(v, key=lambda f: f["rank"], reverse=True) for n, v in out.items()}


def matches_title(x, path, filename):
    # User-supplied shares need positive title evidence and separate season evidence.
    leaf = Path(filename).stem

    def aliases(v):
        v = unicodedata.normalize("NFKC", str(v)).lower()
        base = re.sub(
            r"(?:第[零一二三四五六七八九十\d]+[季期]|(?:second|third|fourth|first|\d+(?:nd|rd|th|st))\s*season|(?:season|s)\s*0?\d{1,2}|\s+\d{1,2})\s*$",
            "",
            v,
            flags=re.I,
        )
        return {norm(v), norm(base)}

    names = (
        set().union(*(aliases(a) for a in [x.get("n"), x.get("j"), *x.get("alt", [])] if a))
        | x["names"]
    )
    src = norm(path + "/" + leaf)
    return any(
        (len(a) >= 3 if re.search(r"[\u3040-\u9fff]", a) else len(a) >= 5) and a in src
        for a in names
    )


def select(x, probe, quality="auto", group="", pin=""):
    pool = candidates(x, probe, quality, group, pin)
    top = {n: r[0] for n, r in pool.items()}
    return top, {v["release"]: v["label"] for v in top.values()}


def wanted(x, l, available, kind="download", specific=()):
    if kind == "repair":
        goal = set(missing(x, l))
    elif kind == "episode":
        goal = set(specific)
    elif x.get("manualConfirmed"):
        goal = set(x["manualEpisodes"])
    elif x["st"] == "FINISHED" and x.get("ep"):
        goal = set(range(1, x["ep"] + 1))
    else:
        goal = set(available)
    _, _, sn, off, p = layout(x, l)
    local = {n - off for n in disk(p, sn)} | {v[0] for v in l.get("episodes", [])}
    if x.get("manualConfirmed"):
        goal.intersection_update(x["manualEpisodes"])
    return sorted(goal - local)

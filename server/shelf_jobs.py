from shelf_match import *
from settings import quark_cmd, EMBEDDED
import sys, subprocess, os, stat
from download_guard import canonical_name, ensure_allowed, owned_seasons, requested_season
from shelf_links import ref


def tasks():
    if not DOWNLOADS or EMBEDDED:
        return []
    rows = json.loads(
        subprocess.check_output(
            quark_cmd("listtasks"),
            stderr=subprocess.DEVNULL,
            timeout=25,
        )
    )
    return [
        (
            norm(Path(i["savepath"]).parent.name),
            int(m[1]),
            share((i.get("shareurl") or "").split("#")[0]),
        )
        for i in rows
        if (not i.get("enddate") or i["enddate"] >= datetime.date.today().isoformat())
        and os.getenv("FANYU_QUARK_CATEGORY", "/动漫/") in i.get("savepath", "")
        and (m := re.search("Season ([0-9]+)/*$", i.get("savepath", "")))
    ]


def manual_folder(x):
    """Use a stable, separate library location for each explicit selection."""
    key = x.get("manualKey")
    if x.get("auditOnly"):
        key = hashlib.sha256(("audit:" + str(x["id"])).encode()).hexdigest()[:24]
    if not isolated(x) or not isinstance(key, str) or not re.fullmatch("[0-9a-f]{24}", key):
        raise ValueError("人工确认记录无效")
    title = x.get("n")
    if not isinstance(title, str):
        raise ValueError("作品标题无效")
    title = re.sub(r'[/\\:*?"<>|\x00-\x1f\x7f]+', " ", title)
    title = re.sub(r"(?i)s(\d+)e(?=\d)", r"S\1 E", title)
    title = " ".join(title.split()).strip(" .-")
    year = str(x.get("year") or "")
    suffix = " (" + year + ")" if x["fmt"] == "MOVIE" and re.fullmatch("[12][0-9]{3}", year) else ""
    suffix += " [Fanyu-" + key[:16] + "]"
    title = title.encode()[: 203 - len(suffix)].decode("utf-8", errors="ignore").rstrip(" .")
    if not title:
        raise ValueError("作品标题无效")
    return title + suffix


def manual_target(x, link):
    name = manual_folder(x)
    fmt, sn, eps = x.get("fmt"), x.get("seasonNo"), x.get("manualEpisodes")
    if (
        fmt not in ("TV", "OVA", "SPECIAL", "MOVIE")
        or x["movie"] != (fmt == "MOVIE")
        or type(sn) is not int
        or (not 1 <= sn <= 99 if fmt == "TV" else sn != 0)
        or not isinstance(eps, list)
        or not eps
        or any(type(n) is not int or not 1 <= n <= 3000 for n in eps)
        or len(eps) != len(set(eps))
        or x.get("ep") != max(eps)
        or x["movie"]
        and eps != [1]
    ):
        raise ValueError("人工确认的类型或季集编号不一致")
    requested = set(eps)
    proofs = x.get("proof")
    if not isinstance(proofs, dict):
        raise ValueError("缺少已确认的文件记录")
    bound = set()
    for entry in x["candidates"]:
        proof = proofs.get(ref(entry["quark"]))
        if (
            not isinstance(proof, dict)
            or not proof
            or any(
                not isinstance(fp, str)
                or not re.fullmatch("[a-f0-9]{16}", fp)
                or type(n) is not int
                or n not in requested
                for fp, n in proof.items()
            )
        ):
            raise ValueError("缺少已确认的文件记录")
        if len(set(proof.values())) != len(proof) or bound.intersection(proof.values()):
            raise ValueError("每集仅可选择一个文件")
        bound.update(proof.values())
    season = None if x["movie"] else sn
    try:
        ensure_allowed(name, season, link)
    except ValueError:
        raise ValueError("该作品或季度已暂停下载")
    return link, name, season


def audit_target(x):
    """Audited releases may be incomplete and have multiple encodes of an episode."""
    from shelf_links import audit_sources

    fmt, sn = x.get("fmt"), x.get("seasonNo")
    total = x.get("ep")
    if (
        not re.fullmatch("[1-9][0-9]{0,8}", str(x.get("id")))
        or fmt not in ("TV", "TV_SHORT", "WEB", "ONA", "OVA", "SPECIAL", "MOVIE")
        or x["movie"] != (fmt == "MOVIE")
        or type(sn) is not int
        or (sn != 0 if fmt in ("MOVIE", "SPECIAL") else not 0 <= sn <= 99)
        or type(total) is not int
        or not 1 <= total <= 3000
        or x["movie"]
        and total != 1
    ):
        raise ValueError("核对作品的类型或季集编号不一致")
    valid = audit_sources(x)
    link = next((row["quark"] for row in x["candidates"] if ref(row["quark"]) in valid), None)
    if not link or not share(link):
        raise ValueError("没有可验证的核对片源")
    name = manual_folder(x)
    season = None if x["movie"] else sn
    try:
        ensure_allowed(name, season, link)
    except ValueError:
        raise ValueError("该作品或季度已暂停下载")
    return link, name, season


def target(x):
    if not DOWNLOADS:
        raise ValueError("本机未启用下载")
    if x.get("auditOnly"):
        return audit_target(x)
    if x.get("segment"):
        from shelf_segments import require_proof
        require_proof(x)
    if x.get("infoOnly"):
        raise ValueError("分篇或特别篇，仅展示资料和片源")
    if not x["candidates"]:
        raise ValueError("没有可用的夸克资源")
    link = x["candidates"][0]["quark"]
    if not share(link):
        raise ValueError("资源链接需要核对")
    if x.get("manualConfirmed"):
        return manual_target(x, link)
    movie = x["movie"]
    if not x["tid"] or not x.get("conf") or x["conf"] < 0.6:
        raise ValueError("作品身份待核对")
    verified = x.get("verifiedExtra") is True
    special = verified and not movie
    if verified:
        route = x["ids"][3]
        from shelf_links import audit_sources

        evidence = x.get("proof", {}).get(ref(link)) or audit_sources(x).get(ref(link), {})
        if x.get("ep") != 1 or 1 not in evidence.values():
            raise ValueError("缺少已核对的单片片源")
        if movie and route != f"movie/{x['tid']}":
            raise ValueError("剧场版编号待核对")
        if special and (
            x["sn"] != 0
            or x["season"] != 0
            or not 1 <= x["first"] <= 3000
            or not x.get("parentName")
            or route != f"tv/{x['tid']}/season/0/episode/{x['first']}"
        ):
            raise ValueError("特别篇集号或所属剧集待核对")
    if (
        not movie
        and not special
        and (x["sn"] == 0 or x["fmt"] in ("MOVIE", "SPECIAL", "MUSIC", "OVA"))
    ):
        raise ValueError("特别篇或版本需要核对")
    if movie and x["fmt"] in ("TV", "TV_SHORT", "ONA", "WEB") and (x.get("ep") or 0) > 1:
        raise ValueError("电影与剧集标记冲突")
    if (
        not movie
        and not special
        and not x.get("segment")
        and x["first"] > 1
        and x["sourceSn"] < 2
        and re.search("部分|篇|半|Part|part", x["n"])
    ):
        raise ValueError("分篇集号需要核对")
    if not movie and not special and x["season"] < 1:
        raise ValueError("季号待核对")
    if x.get("date") and x["date"][:10] > datetime.date.today().isoformat():
        raise ValueError("尚未播出")
    if movie:
        name = x["n"].replace("/", "／").replace("\\", "＼").strip()
        if re.fullmatch(r"[12][0-9]{3}", x.get("year", "")):
            name += " (" + x["year"] + ")"
        season = None
    elif special:
        season = 0
        name = canonical_name(x["parentName"], link, TV)
    else:
        season = x["season"]
        try:
            if not x.get("segment"):
                requested_season(x["candidates"][0]["name"], season)
        except ValueError:
            raise ValueError("资源标题与季号有冲突")
        name = canonical_name(x["candidates"][0]["name"], link, TV)
    if (
        name in ("", ".", "..")
        or name.startswith("-")
        or re.search(r"[/\\\x00-\x1f]", name)
        or len(name.encode()) > 203
    ):
        raise ValueError("目录名不明确")
    try:
        ensure_allowed(name, season, link)
    except ValueError:
        raise ValueError("该作品或季度已暂停下载")
    return link, name, season


def active(x, rows):
    if x["movie"] or isolated(x):
        return False
    codes = {
        share(i["quark"])
        for i in x["candidates"]
        if ref(i["quark"]) not in x.get("auditOnlyCodes", ())
    }
    titles = {
        norm(
            re.sub(
                r"\s*(?:第\s*[一二三四五六七八九十百零两\d]+\s*[季期]|Season\s*\d+|S\d+)\s*$",
                "",
                n,
                flags=re.I,
            )
        )
        for n in [x["n"], *x["alt"]]
    }
    return any(
        sn == x.get("season") and (code in codes or title in titles) for title, sn, code in rows
    )


MOVIE_VIDEO = frozenset(
    ".mkv .mp4 .avi .mov .m4v .ts .webm .m2ts .mts .mpg .mpeg .wmv .flv .vob .ogv .rmvb .iso".split()
)


def movie_check(folder):
    """Check just the movie's publish directory. Never descend into extras or trash."""
    unsafe = dict(status="unsafe", message="影片保存位置异常，请检查目录和符号链接。")
    unwritable = dict(status="unwritable", message="无法读写影片目录，请检查挂载和权限。")
    try:
        if folder.parent != MOV or folder.name in ("", ".", "..") or MOV.is_symlink():
            return unsafe
        if not MOV.is_dir():
            return unwritable
        try:
            mode = folder.lstat().st_mode
        except FileNotFoundError:
            writable = MOV
        else:
            if not stat.S_ISDIR(mode) or folder.resolve().parent != MOV.resolve():
                return unsafe
            writable = folder
            with os.scandir(folder) as files:
                for entry in files:
                    if Path(entry.name).suffix.lower() not in MOVIE_VIDEO:
                        continue
                    try:
                        meta = entry.stat(follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    if stat.S_ISLNK(meta.st_mode):
                        return unsafe
                    if stat.S_ISREG(meta.st_mode) and meta.st_size > 0:
                        return dict(
                            status="video",
                            message="请先核对本地影片，番屿不会覆盖已有视频。",
                        )
        if not os.access(writable, os.W_OK | os.X_OK):
            return unwritable
    except (OSError, RuntimeError):
        return unwritable
    return dict(status="ready", message="下载会保留已有的海报、简介和字幕。")


def on_disk(name, season):
    if season is not None:
        return season in owned_seasons(TV, name)
    return movie_check(MOV / name)["status"] == "video"


def args(k, x):
    link, name, sn = target(x)
    a = [sys.executable, CTL, "autodl", "--link", link, "--shelf-id", k]
    if sn is not None:
        a += ["--season", str(sn)]
    return a


def restrictions(idx, owned, rows):
    blocked = {}
    following = []
    for k, x in idx.items():
        if active(x, rows):
            following.append(k)
        try:
            target(x)
        except ValueError as exc:
            blocked[k] = str(exc)[:40]
    return blocked, following

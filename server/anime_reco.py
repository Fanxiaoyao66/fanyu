#!/usr/bin/env python3
# Anime recommendations v3. See --help.
import json, re, os, sys, time, subprocess, urllib.request, urllib.parse, datetime as dt
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from settings import DATA, TV, JF_TV, JELLYFIN, DOWNLOADS

DB = DATA / "anime_catalog_enriched.json"
STATE = DATA / "anime_reco_state.json"
LOG = DATA / "anime_reco.log"
WEIXIN_SEND = os.getenv("FANYU_WEIXIN_SEND")
OPENCLAW_BIN = os.getenv("FANYU_OPENCLAW_SEND")
QQ_TARGET = os.getenv("FANYU_QQ_TARGET")
QQ_ACCOUNT = os.getenv("FANYU_QQ_ACCOUNT")
FONT_BOLD = os.getenv("FANYU_FONT", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
JF = JELLYFIN
JF_USER, JF_PW = os.getenv("JELLYFIN_USER"), os.getenv("JELLYFIN_PASSWORD")
TZ = dt.timezone(dt.timedelta(hours=8))
DRY = "--dry" in sys.argv or (
    len(sys.argv) > 1 and sys.argv[1] in ("preview", "library", "similar", "stats", "info")
)
EXTRA_WATCHED = []


def log(m):
    line = "%s %s" % (dt.datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S"), m)
    print(line, flush=True)
    if DRY:
        return
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        open(LOG, "a", encoding="utf-8").write(line + "\n")
    except Exception:
        pass


def today_str():
    return dt.datetime.now(TZ).date().isoformat()


def norm(s):
    s = s.strip().lower()
    s = re.sub(r"第[一二三四五六七八九十百零\d]+[季期部]", "", s)
    s = re.sub(r"[s](eason)?\s*\d+", "", s)
    s = re.sub(r"(part)\.?\s*\d+", "", s)
    s = re.sub(r"(剧场版|ova|特别篇|总集篇)", "", s)
    s = re.sub(r"[\s　・·、，,。.!！?？/／〜~\-—:：;；\"'’()（）【】\[\]]", "", s)
    return s.replace("的", "").replace("之", "")


# DeviceId 必须按子命令区分：Jellyfin 对同一 DeviceId 重复登录会吊销旧 token，
import sys as _sys

_DEVMODE = _sys.argv[1] if len(_sys.argv) > 1 else "cron"


def jf_req(path, token=None, body=None, method="GET", _tries=6, *, device=None):
    h = {
        "X-Emby-Authorization": 'MediaBrowser Client="reco", Device="cron", DeviceId="reco-%s", Version="1.0"'
        % (device or _DEVMODE),
        "Content-Type": "application/json",
    }
    if token:
        h["X-Emby-Token"] = token
    data = json.dumps(body).encode() if body is not None else None
    last = None
    for _i in range(_tries):
        try:
            r = urllib.request.Request(JF + path, data=data, headers=h, method=method)
            with urllib.request.urlopen(r, timeout=30) as resp:
                buf = resp.read()
                return json.loads(buf) if buf else {}
        except Exception as e:
            last = e
            if _i < _tries - 1:
                time.sleep(min(5 * (_i + 1), 30))
    raise last


def jf_auth(*, device=None):
    if not (JF and JF_USER and JF_PW):
        raise RuntimeError("Jellyfin 未配置")
    a = jf_req(
        "/Users/AuthenticateByName",
        body={"Username": JF_USER, "Pw": JF_PW},
        method="POST",
        device=device,
    )
    return a["AccessToken"], a["User"]["Id"]


def tmdb_key():
    return os.getenv("TMDB_API_KEY")


def make_grid(items, cols=2):
    # stitch posters into ONE image, each tagged with its number; returns path or None
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception as e:
        log("PIL missing, no grid: %s" % e)
        return None
    W, H = 320, 480
    try:
        font = ImageFont.truetype(FONT_BOLD, 56)
    except Exception:
        font = ImageFont.load_default()
    tiles = []
    for i, e in enumerate(items, 1):
        p = dl_poster(e.get("poster"))
        try:
            img = (
                Image.open(p).convert("RGB").resize((W, H))
                if p
                else Image.new("RGB", (W, H), (40, 40, 40))
            )
        except Exception:
            img = Image.new("RGB", (W, H), (40, 40, 40))
        d = ImageDraw.Draw(img)
        d.rectangle([0, 0, 78, 78], fill=(0, 0, 0))
        d.text((20, 4), str(i), fill=(255, 230, 0), font=font)
        tiles.append(img)
    if not tiles:
        return None
    rows = (len(tiles) + cols - 1) // cols
    grid = Image.new("RGB", (cols * W, rows * H), (18, 18, 18))
    for idx, img in enumerate(tiles):
        r, c = divmod(idx, cols)
        grid.paste(img, (c * W, r * H))
    out = str(image_dir / "grid.jpg")
    grid.save(out, quality=85)
    return out


GENRE_SYN = {
    "机战": ["Mecha"],
    "机甲": ["Mecha"],
    "高达": ["Mecha"],
    "robot": ["Mecha"],
    "异世界": ["Isekai", "Reincarnation"],
    "穿越": ["Isekai", "Reincarnation"],
    "转生": ["Reincarnation", "Isekai"],
    "恋爱": ["Romance"],
    "爱情": ["Romance"],
    "谈恋爱": ["Romance"],
    "甜": ["Romance"],
    "后宫": ["Harem", "Female Harem"],
    "福利": ["@ecchi"],
    "工口": ["@ecchi"],
    "卖肉": ["@ecchi"],
    "里番": ["@hentai"],
    "校园": ["School"],
    "治愈": ["Iyashikei", "Slice of Life"],
    "日常": ["Slice of Life"],
    "搞笑": ["Comedy"],
    "喜剧": ["Comedy"],
    "热血": ["Action", "Shounen"],
    "战斗": ["Action"],
    "动作": ["Action"],
    "冒险": ["Adventure"],
    "奇幻": ["Fantasy"],
    "魔法": ["Magic"],
    "玄幻": ["Fantasy", "Cultivation"],
    "科幻": ["Sci-Fi"],
    "悬疑": ["Mystery"],
    "推理": ["Mystery"],
    "运动": ["Sports"],
    "音乐": ["Music"],
    "美食": ["Food"],
    "游戏": ["Video Games"],
    "历史": ["Historical"],
    "废萌": ["Cute Girls Doing Cute Things", "Slice of Life"],
    "百合": ["Yuri"],
    "致郁": ["Tragedy", "Drama"],
}


def cmd_find():
    q = " ".join(a for a in sys.argv[2:] if not a.startswith("--")).strip()
    if not q:
        print(json.dumps([], ensure_ascii=False))
        return
    db = load_db()
    nq = norm(q)
    scored = []
    for e in db:
        if not e.get("quark"):
            continue
        nm = norm(e.get("name") or "")
        on = norm(e.get("original_name") or "")
        s = 0
        if nq and (nm == nq or on == nq):
            s = 100
        elif nq and ((nq in nm) or (on and nq in on)):
            s = 60 + min(len(nq), 30)
        elif nm and len(nm) >= 2 and nm in nq:
            s = 45
        if s:
            scored.append((s, -len(nm), e))
    scored.sort(key=lambda x: (-x[0], x[1]))
    seen = set()
    matches = []
    for _, _2, e in scored:
        if e["name"] in seen:
            continue
        seen.add(e["name"])
        matches.append(e)
        if len(matches) >= 8:
            break
    print(
        json.dumps(
            [
                {
                    "i": i,
                    "name": e["name"],
                    "year": e.get("year"),
                    "original_name": e.get("original_name"),
                    "quark": e["quark"],
                }
                for i, e in enumerate(matches, 1)
            ],
            ensure_ascii=False,
        )
    )


import collections as co
import contextlib

if os.name == "posix":
    import fcntl
import sqlite3
import tempfile
import concurrent.futures
from anime_rank import Ranker, key, num
import anime_meta

PROFILE = DATA / "anime_taste_profile.json"
HISTORY = Path(os.getenv("FANYU_PLAYBACK_DB", DATA / "playback_reporting.db")).resolve()
MEDIA = TV
WEEKLY_N = 6
SIMILAR_N = 3
GENRE_SYN.update(
    {
        "甜宠": ["Romance"],
        "同居": ["Cohabitation"],
        "职场": ["Work", "Office"],
        "大学": ["College"],
        "耽美": ["Boys' Love"],
        "逆后宫": ["Male Harem"],
        "美食": ["Food", "Cooking"],
        "悬疑": ["Mystery", "Thriller"],
        "推理": ["Mystery"],
        "穿越": ["Isekai", "Reincarnation"],
        "奇幻": ["Fantasy", "Isekai"],
        "异世界": ["Isekai"],
        "百合": ["Yuri"],
        "致郁": ["Tragedy"],
        "里番": ["@hentai"],
        "甜": ["Romance"],
        "纯爱": ["Romance"],
        "社团": ["School Club"],
    }
)
if DRY:
    _DEVMODE = "preview-" + str(os.getpid())


GENRE_SYN.update({x: [x] for x in list(anime_meta.LABEL_WEIGHT) + ["恋爱主线", "校园青春", "伙伴冒险"]})
GENRE_SYN.update(
    {
        "感情进展": ["感情推进", "直球恋爱"],
        "智斗": ["策略智斗"],
        "作画好": ["作画好评"],
        "直球": ["直球恋爱"],
        "甜度高": ["甜度好评"],
    }
)


GENRE_SYN.update(
    {k: ["@ecchi"] for k in ("福利番", "福利向", "福利", "肉番", "卖肉", "ecchi", "fanservice")}
)
GENRE_SYN.update({k: ["@hentai"] for k in ("里番", "裏番", "hentai")})
GENRE_SYN.update(
    {
        "强福利": ["@strong"],
        "福利候选": ["@maybe"],
        "含福利候选": ["@broad"],
        "成人相关": ["@mature"],
        "时间循环": ["轮回重置"],
        "轮回重置": ["轮回重置"],
    }
)


def read_json(path):
    with path.open(encoding="utf-8-sig") as f:
        return json.load(f)


def load_db():
    db = read_json(DB)
    if not isinstance(db, list) or not db:
        raise ValueError("动漫目录为空")
    db = anime_meta.apply_catalog(db, DATA / "anime_metadata_v4.json")
    for entry in db:
        for label in entry.get("ai_tags", {}):
            GENRE_SYN.setdefault(label, [label])
    return db


def load_state():
    # Refuse to overwrite malformed state or erase download mappings on transient errors.
    state = read_json(STATE) if STATE.exists() else {}
    if isinstance(state.get("pushed"), list):
        state["pushed"] = {n: today_str() for n in state["pushed"]}
    for k, t in (
        ("pushed", dict),
        ("finished_seen", list),
        ("last_push", list),
        ("blocked", list),
        ("feedback", dict),
    ):
        if not isinstance(state.setdefault(k, t()), t):
            raise ValueError("状态格式错误 " + k)
    return state


def save_state(state):
    if DRY:
        return
    fd, path = tempfile.mkstemp(dir=STATE.parent, prefix=".reco-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(path, STATE)
    finally:
        Path(path).unlink(missing_ok=True)


def playback(uid):
    """Read the local plugin database through a read-only connection, for this account only."""
    if not HISTORY.is_file():
        return []
    try:
        with contextlib.closing(
            sqlite3.connect(HISTORY.as_uri() + "?mode=ro", uri=True, timeout=1.5)
        ) as c:
            return c.execute(
                """SELECT lower(replace(ItemId,'-','')), substr(DateCreated,1,10), PlayDuration
                FROM PlaybackActivity WHERE lower(replace(UserId,'-',''))=? AND ItemType='Episode'
                AND PlayDuration>0""",
                (uid.replace("-", "").lower(),),
            ).fetchall()
    except sqlite3.Error as exc:
        log("播放时长暂不可用，使用正片已看记录 " + type(exc).__name__)
        return []


def summarize(shows, episodes, events, today):
    by_id = co.defaultdict(list)
    for eid, day, seconds in events:
        if seconds >= 60:
            by_id[eid].append((day, seconds))
    by_show = co.defaultdict(dict)
    for ep in episodes:
        sn, no = ep.get("ParentIndexNumber"), ep.get("IndexNumber")
        if not sn or not no or sn < 1 or no < 1 or ep.get("IsVirtualItem"):
            continue
        sid = ep.get("SeriesId")
        ud = ep.get("UserData") or {}
        row = by_show[sid].setdefault(
            (sn, no), {"done": False, "progress": False, "plays": [], "length": 0, "last": ""}
        )
        row["done"] |= bool(ud.get("Played"))
        row["progress"] |= bool(ud.get("PlaybackPositionTicks") or ud.get("PlayCount"))
        row["last"] = max(row["last"], ud.get("LastPlayedDate") or "")
        row["plays"].extend(by_id[ep["Id"].replace("-", "").lower()])
        row["length"] = max(row["length"], num(ep.get("RunTimeTicks")) / 1e7)
    result = []
    for it in shows:
        eps = by_show[it["Id"]]
        deep = co.Counter()
        seconds = 0
        played = 0
        started = False
        last = ""
        for row in eps.values():
            played += int(row["done"])
            started |= bool(row["plays"] or row["progress"] or row["done"])
            last = max(last, row["last"])
            length = row["length"] or 1440
            watched = min(length, sum(t for d, t in row["plays"]))
            seconds += watched
            if watched >= max(150, length * 0.60):
                deep[max(row["plays"], key=lambda p: p[1])[0]] += 1
        latest = max(deep, default=None)
        age = (today - dt.date.fromisoformat(latest)).days if latest else 9999
        result.append(
            dict(
                name=it["Name"],
                id=it["Id"],
                original=it.get("OriginalTitle"),
                folder=Path(it.get("Path") or "").name,
                tmdb=(it.get("ProviderIds") or {}).get("Tmdb"),
                favorite=bool((it.get("UserData") or {}).get("IsFavorite")),
                total=len(eps),
                played=played,
                started=started,
                deep=sum(deep.values()),
                burst=max(deep.values(), default=0),
                latest=latest,
                age=age,
                seconds=seconds,
                eps=set(eps),
                last=last,
            )
        )
    return result


def get_library():
    token, uid = jf_auth()
    try:
        views = jf_req("/Users/" + uid + "/Views", token)["Items"]
        ids = [v["Id"] for v in views if v.get("CollectionType") == "tvshows" and v["Name"] == JF_TV]
        if len(ids) != 1:
            raise RuntimeError("无法唯一定位 Jellyfin 动漫库")

        def items(typ):
            out = []
            while True:
                q = urllib.parse.urlencode(
                    dict(
                        ParentId=ids[0],
                        Recursive="true",
                        IncludeItemTypes=typ,
                        Fields="ProviderIds,OriginalTitle,Path" if typ == "Series" else "SeriesId",
                        SortBy="SortName",
                        SortOrder="Ascending",
                        EnableImages="false",
                        EnableUserData="true",
                        StartIndex=len(out),
                        Limit=1000,
                    )
                )
                batch = jf_req("/Users/" + uid + "/Items?" + q, token)
                out.extend(batch["Items"])
                if len(out) >= batch["TotalRecordCount"]:
                    break
                if not batch["Items"]:
                    raise RuntimeError("Jellyfin 分页不完整")
            if not out or len({i["Id"] for i in out}) != len(out):
                raise RuntimeError("Jellyfin 列表异常，停止推荐")
            return out

        shows = items("Series")
        episodes = items("Episode")
    finally:
        try:
            jf_req("/Sessions/Logout", token, {}, "POST", 1)
        except Exception:
            pass
    result = summarize(shows, episodes, playback(uid), dt.date.fromisoformat(today_str()))
    if not any(s["total"] for s in result):
        raise RuntimeError("Jellyfin 未返回正片")
    return result


def make_model(state, series=None):
    series = series if series is not None else (get_library() if JF else [])
    folders = (
        [p.name for p in MEDIA.iterdir() if not p.name.startswith((".", "@", "#"))]
        if MEDIA.is_dir()
        else []
    )
    return Ranker(
        load_db(),
        series,
        read_json(PROFILE) if PROFILE.exists() else {},
        state,
        EXTRA_WATCHED,
        folders,
        dt.date.fromisoformat(today_str()),
    )


def metadata(tid):
    if not str(tid).isdigit():
        return None
    try:
        url = "https://api.themoviedb.org/3/tv/%s?api_key=%s&language=zh-CN" % (tid, tmdb_key())
        with urllib.request.urlopen(url, timeout=5) as p:
            obj = json.load(p)
            return obj if str(obj["id"]) == str(tid) else None
    except Exception:
        return None


def completed(s, meta):
    # "All local episodes played" is insufficient if only part of the show was downloaded.
    if not meta or meta.get("status") not in ("Ended", "Canceled"):
        return False
    season_counts = {
        x["season_number"]: int(x.get("episode_count") or 0)
        for x in meta.get("seasons", [])
        if x.get("season_number", 0) > 0
    }
    expected = {(sn, i) for sn, count in season_counts.items() for i in range(1, count + 1)}
    return bool(
        expected
        and all(season_counts.values())
        and s["played"] == s["total"]
        and expected <= s["eps"]
        and len(expected) >= int(meta.get("number_of_episodes") or 0)
    )


def share_available(url):
    """Anonymous, read-only listing for the referenced folder only. Unknown is not a dead link."""
    endpoint = "https://drive-pc.quark.cn/1/clouddrive/share/sharepage/"

    def call(method, args, data=None):
        req = urllib.request.Request(
            endpoint + method + "?" + urllib.parse.urlencode(dict(pr="ucpro", fr="pc", **args)),
            headers={
                "User-Agent": "Mozilla/5.0",
                "Content-Type": "application/json",
                "Referer": "https://pan.quark.cn/",
            },
            data=json.dumps(data).encode() if data is not None else None,
        )
        with urllib.request.urlopen(req, timeout=4) as f:
            return json.load(f)

    try:
        share = re.search(r"/s/([\w-]+)", url)[1]
        pwd = re.search(r"pwd=(\w+)", url)
        folders = re.findall(r"/(\w{32})(?=[-/]|$)", url)
        token = call("token", {}, dict(pwd_id=share, passcode=pwd[1] if pwd else ""))
        if token.get("code") in (41004, 41008) or re.search(
            "已取消分享|文件不存在|分享已失效|分享已过期", str(token.get("message"))
        ):
            return False
        stoken = token["data"]["stoken"]
        result = call(
            "detail",
            dict(
                pwd_id=share,
                stoken=stoken,
                pdir_fid=folders[-1] if folders else 0,
                _page=1,
                _size=10,
                _fetch_total=1,
                force=0,
                ver=2,
            ),
        )
        if result.get("code") == 0:
            return bool(result["data"]["list"])
        if result.get("code") == 41004:
            return False
    except Exception:
        pass
    return None


def inspect_title(row):
    online = share_available(row["quark"])
    return online, metadata(row.get("tmdb_id")) if online is not False else None


def verified(picks, n):
    # Only probe Quark when the owner has enabled the integration.
    if not DOWNLOADS:
        return picks[:n]
    result = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        i = 0
        while i < len(picks) and len(result) < n:
            batch = picks[i : i + n - len(result)]
            i += len(batch)
            for row, (online, meta) in zip(batch, pool.map(inspect_title, batch)):
                if online is False:
                    continue
                row["_available"] = online
                if meta:
                    if (
                        meta.get("status") in ("Planned", "In Production", "Pilot")
                        or (meta.get("first_air_date") or "") > today_str()
                    ):
                        continue
                    if meta.get("genres") and not any(g["id"] == 16 for g in meta["genres"]):
                        continue
                    if meta.get("original_language") not in ("zh", "ja"):
                        continue
                    row["_first"] = meta.get("first_air_date", "")[:4]
                    row["_length"] = next(
                        (
                            s["episode_count"]
                            for s in meta.get("seasons", [])
                            if s.get("season_number") == 1
                        ),
                        None,
                    )
                    row["_ended"] = meta.get("status") in ("Ended", "Canceled")
                elif num(row.get("year")) >= int(today_str()[:4]) or not row.get("year"):
                    continue
                result.append(row)
    return result


def dl_poster(url):
    if not url or not re.match(r"https://(image\.tmdb\.org|s4\.anilist\.co)/", url):
        return None
    try:
        out = image_dir / ("tile%d.jpg" % len(list(image_dir.iterdir())))
        with urllib.request.urlopen(url, timeout=7) as f:
            out.write_bytes(f.read(6000000))
        return str(out)
    except Exception:
        log("海报暂不可用")
        return None


def concise(n):
    for prefix, label in [
        ("被放逐的作弊", "被放逐的作弊赋予魔术师"),
        ("青春猪头少年", "青春猪头少年"),
        ("和班上第二可爱", "班上第二可爱"),
        ("关于我转生变成史莱姆", "转生史莱姆"),
        ("因为不是真正的伙伴", "被逐出勇者队伍"),
        ("无职转生", "无职转生"),
        ("与奔驰于透明之夜", "透明之夜"),
        ("世界顶尖的暗杀者", "世界顶尖的暗杀者"),
        ("想要成为影", "影之实力者"),
        ("夫妇以上", "夫妇以上，恋人未满"),
    ]:
        if n.startswith(prefix):
            return label
    return n if len(n) < 19 else n[:16] + "…"


# Short, spoiler-free premises, kept separate from ranking. Fall back to the catalog tags.
PREMISES = {
    "薰香花朵凛然绽放": "两所学校彼此看不顺眼，两人的故事却从蛋糕店开始。",
    "这公司有我喜欢的人": "同事眼里的冤家，私下已经在秘密交往。",
    "没有辣妹会对阿宅温柔!?": "一个内向的动漫迷，意外和班上两个性格相反的女生聊到了一起。",
    "棱镜恋曲": "留学伦敦的莉莉只有半年时间争第一，偏偏对手也是让她心动的人。",
    "魔法公主的小烦恼": "公主梦见自己被放逐，开始想办法改写未来。",
    "狼与香辛料 行商邂逅贤狼": "行商和狼神结伴北上，一路做买卖，也一路试探彼此的心意。",
    "迷宫饭": "为了救回妹妹，冒险小队决定一路打怪，一路把怪物做成饭。",
    "伪恋": "为了让两个家族休战，两个互相看不顺眼的人只好假装交往。",
    "虚构推理": "遇到妖怪作乱，琴子的办法是编出一个更让人信服的解释。",
    "矢野同学观察日记／矢野同学的普通日常": "班长开始留心那个每天都带着新伤来上课的同学。",
    "理科生坠入情网故尝试证明": "告白之后，两名研究生决定做实验，证明什么叫喜欢。",
    "异国日记": "独居小说家接回失去父母的外甥女，两个陌生人从头学着一起生活。",
    "透明男与人类女～不久成为夫妇的二人": "侦探能让自己隐身，事务所里看不见的同事却总能找到他。",
    "夏日口袋 Summer Pockets": "少年去海岛整理祖母的遗物，遇到一个望着海面出神的女孩。",
    "宅男腐女恋爱真难": "在公司拼命隐藏爱好的成海，偏偏碰上了知根知底的老朋友。",
    "久保同学不放过我": "全班都容易忽略白石，只有久保同学总能找到他。",
    "小智是女孩啦！／智酱是女生！": "小智向青梅竹马表白，对方却一直把她当成最好的哥们。",
    "百变的七仓同学 / 疑似后宫": "同一个戏剧社的学妹，靠切换角色和学长谈起了恋爱。",
    "安闲领主的愉快领地防卫": "被家人送去边境后，少年把不受看好的生产魔法用在了建设村子上。",
    "月色真美": "同班的两个人当面都不太会说话，很多心事留到了聊天窗口。",
    "放学后失眠的你": "两个睡不着的人在天文台碰面，开始一起拍星空。",
    "治愈魔法的错误使用方法": "被卷进勇者召唤的普通人，被救援队拉去接受体能特训。",
    "路人女主的养成方法": "男主想做一款恋爱游戏，邀请低调的同班同学当女主角的原型。",
    "香格里拉边境": "专挑烂游戏挑战的玩家，把折腾出的技巧带进一款热门网游。",
    "结缘甘神神社": "备考医学院的男生借住神社，迎接他的是三姐妹和继承神社的难题。",
}


def premise(r):
    if r["name"] in PREMISES:
        return PREMISES[r["name"]]
    tags = r["_tags"]
    if tags & {"Tragedy", "Gore", "Horror"}:
        return "留意" + ("悲剧色彩。" if "Tragedy" in tags else "偏重口的场面。")
    return ""


def build_text(title, items, local=False):
    lines = [title]
    for i, r in enumerate(items, 1):
        year = r.get("_first") or r.get("year")
        detail = [str(year)] if year else []
        if local:
            detail.append("库内%d集" % r["_episodes"])
        elif r.get("_length") and r.get("_ended"):
            detail.append("首季%d集" % r["_length"])
        detail.append(r["_lane"])
        lines.extend(["", "[%d]《%s》 %s" % (i, r["name"], " · ".join(detail))])
        line = anime_meta.tagline(r)
        if line:
            lines.append(line)
        anchor = concise(r["_anchor"])
        hook = premise(r)
        if hook:
            lines.append(hook)
        lines.append(("和《%s》的共同点是" % anchor if anchor else "看点有") + r["_reason"] + "。")
        if not local:
            lines.append(r["quark"])
    if not local and any(r.get("_available") is None for r in items):
        unknown = "、".join(str(i) for i, r in enumerate(items, 1) if r.get("_available") is None)
        lines += ["", "第" + unknown + "项分享目录暂时无法核实，请以打开时的状态为准。"]
    if not local and not DRY:
        lines += ["", "回复「下载 2」才会下载。也可说「喜欢 2」「不感兴趣 2」「看过 2」「别再推 2」。"]
    return "\n".join(lines)


def deliver(msg, img):
    def run(channel, args):
        try:
            proc = subprocess.run(args, text=True, capture_output=True, timeout=100)
            if proc.returncode == 0:
                return True
            log(channel + " 返回 " + str(proc.returncode))
        except Exception as exc:
            log(channel + " " + type(exc).__name__)
        return False

    if not (WEIXIN_SEND or (OPENCLAW_BIN and QQ_TARGET and QQ_ACCOUNT)):
        print(msg)
        return ["console"]
    wx = WEIXIN_SEND and run(
        "微信", [WEIXIN_SEND] + (["--image-file", img] if img else []) + ["--message", msg]
    )
    qq = [
        OPENCLAW_BIN,
        "message",
        "send",
        "--channel",
        "qqbot",
        "--account",
        QQ_ACCOUNT,
        "--target",
        QQ_TARGET,
    ]
    if img and all(qq):
        run("QQ海报", qq + ["--media", img])
    qq_ok = all(qq) and run("QQ文字", qq + ["--message", msg])
    if not (wx or qq_ok):
        raise RuntimeError("两个渠道文字均未送达，保留上一批编号")
    return [ch for ch, ok in [("微信", wx), ("QQ", qq_ok)] if ok]


def push(title, picks, state, kind):
    global image_dir
    if not picks:
        print("没有找到符合条件且近期未推荐的作品。")
        return False
    msg = build_text(title, picks, kind == "library")
    if DRY:
        if kind != "library":
            print("预览 · 编号仅供本次查看，不改变最近推送。")
        print(msg)
        return True
    with tempfile.TemporaryDirectory(prefix="reco_") as folder:
        image_dir = Path(folder)
        try:
            grid = make_grid(picks)
        except Exception:
            log("拼图暂不可用，继续发送文字")
            grid = None
        delivered = deliver(msg, grid)
    for p in picks:
        state["pushed"][p["name"]] = today_str()
    state["last_push"] = [dict(i=i, name=p["name"], quark=p["quark"]) for i, p in enumerate(picks, 1)]
    save_state(state)
    log("%s pushed %d: %s via %s" % (kind, len(picks), [p["name"] for p in picks], delivered))
    return True


def stats(model):
    ss = model.series
    print(
        "动漫 %d 部，正片 %d 集，已看 %d 集，有播放时长 %d 部，按单集片长封顶 %.1f 小时。"
        % (
            len(ss),
            sum(s["total"] for s in ss),
            sum(s["played"] for s in ss),
            sum(s["seconds"] > 0 for s in ss),
            sum(s["seconds"] for s in ss) / 3600,
        )
    )
    print(
        "资源目录 %d 条，关联 %d 部馆藏，正向参考 %d 部，口味档案参考 %d 部。"
        % (
            len(model.rows),
            len(model.matched),
            len(model.positive),
            sum(bool(r["_keys"] & model.anchors) for w, n, r in model.positive.values()),
        )
    )
    for w, title, r in sorted(model.positive.values(), key=lambda a: -a[0])[:15]:
        s = model.by_name.get(title, {})
        print(
            "%.2f %s 已看 %s/%s 深看 %s 最近 %s"
            % (
                w,
                title,
                s.get("played"),
                s.get("total"),
                s.get("deep"),
                s.get("latest") or "无窗口记录",
            )
        )


def watch(state, init=False):
    ss = get_library()
    fully = [s for s in ss if s["total"] and s["played"] == s["total"]]
    seen = set(state["finished_seen"])
    ids = set(state.get("finished_ids", []))
    pending = []
    for s in fully:
        if s["id"] in ids or s["name"] in seen:
            ids.add(s["id"])
            continue
        # A library rescan, historical sync, or removal of an unwatched episode is not a new finish.
        try:
            recent = dt.datetime.fromisoformat(s["last"].replace("Z", "+00:00")).astimezone(TZ)
            fresh = dt.timedelta(0) <= dt.datetime.now(TZ) - recent < dt.timedelta(hours=36)
        except (TypeError, ValueError):
            fresh = False
        if init or not fresh:
            seen.add(s["name"])
            ids.add(s["id"])
        else:
            pending.append(s)
    if pending:
        model = make_model(state, ss)
        for s in sorted(pending, key=lambda s: s["last"], reverse=True):
            ref = model.matched.get(s["id"])
            if ref:
                meta = metadata(s.get("tmdb"))
                if not meta:
                    continue  # Retry transient API errors within the fresh window.
                if completed(s, meta):
                    ref = dict(ref, _reference=s["name"])
                    picks = verified(model.rank(9, ref=ref), SIMILAR_N)
                    if picks:
                        seen.add(s["name"])
                        ids.add(s["id"])
                        state.update(finished_seen=sorted(seen), finished_ids=sorted(ids))
                        push("看完《%s》，下一部可以试试" % s["name"], picks, state, "watch")
                        return  # Keep a single, unambiguous batch for numeric replies.
            seen.add(s["name"])
            ids.add(s["id"])
    if set(state["finished_seen"]) != seen or set(state.get("finished_ids", [])) != ids:
        state.update(finished_seen=sorted(seen), finished_ids=sorted(ids))
        save_state(state)
    if init or pending or DRY:
        print("watch: 本轮无符合条件的新完结")


def feedback(state, cmd, args):
    recent = {str(x["i"]): x["name"] for x in state["last_push"]}
    if not args:
        raise ValueError("请给出准确片名或最近推荐编号")
    targets = []
    for a in args:
        if a.isdigit():
            if a not in recent:
                raise ValueError("编号不在最近一批内")
            a = recent[a]
        if not key(a):
            raise ValueError("片名为空")
        targets.append(a)
    for n in targets:
        if cmd == "block":
            state["blocked"] = sorted(set(state["blocked"]) | {n})
        else:
            from anime_rank import names

            for prev in list(state["feedback"]):
                if names(prev) & names(n):
                    del state["feedback"][prev]
            if cmd in ("reset", "like"):
                state["blocked"] = [b for b in state["blocked"] if not names(b) & names(n)]
            if cmd != "reset":
                state["feedback"][n] = cmd
    save_state(state)
    print(("预览，未写入 " if DRY else "") + cmd + " " + "、".join(targets))


def main(cmd, args):
    if cmd == "info":
        return anime_meta.show(load_db(), " ".join(args))
    if cmd == "find":
        return cmd_find()
    if cmd in ("help", "--help", "-h"):
        print(
            "weekly | watch [--init] | preview [类型] [数量] | similar <片名> [数量] | library [类型] [数量] | stats | recco [类型] [数量] | info <片名> | find <片名> | dl <编号...> | like/dislike/seen/block/reset <片名或编号...> | --dry"
        )
        return
    state = load_state()
    if cmd == "dl":
        nums = [int(a) for a in args if a.isdigit()]
        lookup = {x["i"]: x for x in state["last_push"]}
        print(json.dumps([lookup[n] for n in nums if n in lookup], ensure_ascii=False))
        return
    if cmd in ("like", "dislike", "block", "seen", "reset"):
        return feedback(state, cmd, args)
    if cmd == "watch":
        return watch(state, "--init" in sys.argv)
    if cmd not in ("weekly", "recco", "preview", "library", "similar", "stats"):
        raise ValueError("未知命令，运行 --help 查看用法")
    model = make_model(state)
    if cmd == "stats":
        return stats(model)
    n = SIMILAR_N if cmd == "similar" else WEEKLY_N
    if args and args[-1].isdigit() and (cmd != "similar" or len(args) > 1):
        n = max(1, min(12, int(args.pop())))
    query = " ".join(args)
    ref = None
    title = "本周动漫推荐"
    if cmd == "similar":
        source = model.resolve(query)
        if not query or not source:
            print("未匹配到可比较的作品，请使用完整片名。")
            return
        ref = dict(source, _reference=query)
        title = "和《%s》相似的番" % query
        query = ""
    elif cmd == "library":
        title = "已在 Jellyfin，尚未开看"
    elif cmd == "recco" or query:
        title = "为你推荐" + (" · " + query if query else "")
    local = cmd == "library"
    picks = model.rank(n if local else n + 8, query, GENRE_SYN, ref, local)
    if not local:
        picks = verified(picks, n)
    push(title, picks, state, cmd)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "help"
    args = [a for a in sys.argv[2:] if not a.startswith("--")]
    if cmd == "--dry":
        cmd = "weekly"
    try:
        if DRY or cmd in ("--help", "help", "-h", "dl", "find"):
            main(cmd, args)
        else:
            with (DATA / ".anime_reco.lock").open("a") as lock:
                if os.name == "posix":
                    fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
                main(cmd, args)
    except Exception as exc:
        log("FATAL %s %s" % (cmd, type(exc).__name__))
        if not DRY and cmd in ("weekly", "watch"):
            try:
                deliver("动漫推荐任务失败 " + cmd + " " + type(exc).__name__, None)
            except Exception:
                pass
        raise

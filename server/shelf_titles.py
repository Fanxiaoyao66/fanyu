"""Chinese-only episode naming. Only the catalog's TMDB id and season leave the NAS."""

import json, re, time, urllib.parse, urllib.request, os, unicodedata
from pathlib import Path
from shelf_transfer import BASE, atomic


def chinese_title(value):
    if not isinstance(value, str):
        return ""
    s = unicodedata.normalize("NFC", value)
    s = re.sub(r'[\x00-\x1f\x7f-\x9f\\/:*?"<>|\u202a-\u202e\u2066-\u2069]+', " ", s)
    s = " ".join(s.split()).strip(". ")
    if not re.search(r"[\u3400-\u9fff]", s) or re.search(r"[\u3040-\u30ff\uac00-\ud7af]", s):
        return ""
    if re.fullmatch(
        r"(?i)(?:第\s*)?[0-9〇零一二三四五六七八九十百千万两]+\s*(?:集|话|話|期|回|幕|章)|待定|未命名|暂无标题|无标题|未知|未定|第\s*\d+\s*季\s*第\s*\d+\s*集",
        s,
    ):
        return ""
    if re.search(r"(?i)S\d+E\d+", s):
        return ""
    return s


def filename(stem, title, ext):
    title = chinese_title(title)
    if title and len((stem + " - " + title + ".zh.ass").encode()) <= 250:
        return stem + " - " + title + ext
    return stem + ext


def request(tid, season):
    env = os.environ
    q = {"language": "zh-CN"}
    headers = {"Accept": "application/json", "User-Agent": "Fanyu/3.1"}
    if env.get("TMDB_API_KEY"):
        q["api_key"] = env["TMDB_API_KEY"]
    elif env.get("TMDB_BEARER_TOKEN"):
        headers["Authorization"] = "Bearer " + env["TMDB_BEARER_TOKEN"]
    else:
        raise ValueError("credentials missing")
    url = "https://api.themoviedb.org/3/tv/%d/season/%d?" % (tid, season) + urllib.parse.urlencode(
        q
    )
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=5) as r:
        data = json.loads(r.read(8 * 1024**2))
    if int(data["season_number"]) != season:
        raise ValueError("unexpected season")
    entries = {}
    for e in data["episodes"]:
        if e.get("season_number", season) != season or int(e.get("show_id") or tid) != tid:
            continue
        n = int(e["episode_number"])
        title = chinese_title(e.get("name"))
        if title and n > 0:
            entries[str(n)] = title
    return entries


def names(x, numbers):
    if x.get("manualConfirmed") or x.get("auditOnly"):
        return {}
    try:
        tid = int(x["tid"])
        sn = int(x["sn"])
        first = int(x.get("first") or 1)
        if tid <= 0 or sn < 0 or (sn == 0 and not x.get("verifiedExtra")) or first <= 0:
            return {}
        if sn != int(x.get("season") or sn) and first == 1:
            return {}
        cache = BASE / "cache" / ("tmdb-zh-%d-%d.json" % (tid, sn))
        titles = {}
        try:
            titles = json.loads(cache.read_bytes())
        except Exception:
            pass
        if (
            not titles
            or time.time() - cache.stat().st_mtime > 21600
            or any(str(n + first - 1) not in titles for n in numbers)
        ):
            try:
                titles = request(tid, sn)
                if titles:
                    atomic(cache, titles)
            except Exception:
                pass
        return {n: chinese_title(titles.get(str(n + first - 1))) for n in numbers}
    except Exception:
        return {}

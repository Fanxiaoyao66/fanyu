"""Populate a private, bounded read-through cache. No download or notification commands."""

import json, os, sys, time, threading, requests, concurrent.futures as cf, re, collections, datetime as dt
from pathlib import Path

ROOT = (
    Path(os.environ.get("FANYU_HOME", Path(__file__).resolve().parents[2] / "runtime")).resolve()
    / "data"
    / "anime-meta"
)
ROOT.mkdir(parents=True, exist_ok=True)
os.chdir(ROOT)
CACHE = Path("cache")
CACHE.mkdir(exist_ok=True)
PROXY = {}


def read(path):
    return json.loads(Path(path).read_text())


def save(path, obj):
    p = Path(path)
    f = p.with_suffix(".tmp-" + str(os.getpid()) + "-" + str(threading.get_ident()))
    f.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))
    os.replace(f, p)


def catalog():
    return read("../anime_catalog_enriched.json")


def tmdbkey():
    return os.environ["TMDB_API_KEY"]


tls = threading.local()
gate = threading.Lock()
next_send = 0
pause = 0


def get(url, kind, params):
    global next_send, pause
    if not hasattr(tls, "session"):
        tls.session = requests.Session()
        tls.session.headers.update({"User-Agent": "Fanyu/3.8 (https://github.com/Fanxiaoyao66/fanyu)"})
    gap = 0.38 if kind == "bg" else 0.17
    with gate:
        t = max(next_send, pause, time.monotonic())
        next_send = t + gap
    time.sleep(max(0, t - time.monotonic()))
    if pause > time.monotonic():
        time.sleep(pause - time.monotonic())
    resp = tls.session.get(url, params=params, timeout=(5, 12), proxies=PROXY if kind == "bg" else {})
    if resp.status_code == 429:
        with gate:
            pause = time.monotonic() + max(10, min(180, int(resp.headers.get("Retry-After", 60))))
    resp.raise_for_status()
    return resp.json()


def fetch(k, ttl):
    path = CACHE / (k + ".json")
    if path.exists() and time.time() - path.stat().st_mtime < ttl * 86400:
        return "cached"
    kind, ident = k.split("_")
    if kind != "bg" and not os.getenv("TMDB_API_KEY"):
        return "disabled"
    for attempt in range(2):
        try:
            if kind == "bg":
                r = get("https://next.bgm.tv/p1/subjects/" + ident + "/comments", "bg", {"limit": 28})
                data = [
                    re.sub(r"https?://\S+|@\S+", "", str(row.get("comment") or ""))[:220]
                    for row in r["data"]
                    if len(str(row.get("comment") or "").strip()) >= 8
                ]
                obj = {"texts": list(dict.fromkeys(data))[:20], "count": r["total"]}
            else:
                j = get(
                    "https://api.themoviedb.org/3/" + kind + "/" + ident,
                    kind,
                    {"api_key": tmdbkey(), "language": "zh-CN"},
                )
                if str(j.get("id")) != ident:
                    return "mismatch"
                obj = {
                    x: j.get(x)
                    for x in (
                        "id",
                        "vote_average",
                        "vote_count",
                        "name",
                        "title",
                        "original_name",
                        "original_title",
                        "status",
                        "first_air_date",
                        "release_date",
                        "poster_path",
                        "original_language",
                        "number_of_episodes",
                    )
                }
                obj["genres"] = [g["id"] for g in j.get("genres", [])]
                obj["summary"] = (j.get("overview") or "")[:580]
                obj["seasons"] = [
                    [s.get("season_number"), s.get("air_date"), s.get("episode_count")]
                    for s in j.get("seasons", [])
                ]
            obj["checked"] = dt.date.today().isoformat()
            save(path, obj)
            return "ok"
        except requests.HTTPError as x:
            error = str(x.response.status_code)
            if error in ("404", "400", "401", "403"):
                return error
        except Exception as e:
            error = type(e).__name__
        if not attempt:
            time.sleep(2)
    return error


def batch(todo, kind, ttl, limit=10000):
    todo = list(dict.fromkeys(todo))
    todo = [
        k
        for k in todo
        if not (p := CACHE / (k + ".json")).exists() or time.time() - p.stat().st_mtime >= ttl * 86400
    ][:limit]
    print(dt.datetime.now(), kind, len(todo), flush=True)
    stats = collections.Counter()
    workers = 3 if kind == "bg" else 6
    with cf.ThreadPoolExecutor(workers) as ex:
        for start in range(0, len(todo), 60):
            stats.update(ex.map(lambda k: fetch(k, ttl), todo[start : start + 60]))
            print(dt.datetime.now().time(), kind, stats, flush=True)
            if sum(stats.values()) >= 60 and stats["ok"] < 0.1 * sum(stats.values()):
                break
    return stats


if __name__ == "__main__":
    jobs = [
        e["media_type"] + "_" + str(e["tmdb_id"])
        for e in catalog()
        if e.get("media_type") in ("movie", "tv") and str(e.get("tmdb_id", "")).isdigit()
    ]
    batch(jobs, "tmdb", 10)

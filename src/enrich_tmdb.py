#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 1 - match every catalog title to TMDB. Adds canonical metadata and, crucially,
the Japanese `original_name` (the join key to AniList in stage 2). Concurrent.

catalog.json -> catalog_tmdb.json (adds: matched, tmdb_id, original_name, vote, year,
genres, poster, ...).

Note: in mainland China api.themoviedb.org may be blocked -- run this stage on a host
that can reach it (e.g. your NAS). Get a free key at themoviedb.org/settings/api.

Usage:  python3 src/enrich_tmdb.py [--config config.json]
"""
import sys, os, re, json, time, threading, urllib.request, urllib.error, urllib.parse
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from taste_core import load_config, load_json, save_json  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

GEN = {16: "Animation", 12: "Adventure", 28: "Action", 35: "Comedy", 80: "Crime", 99: "Documentary",
       18: "Drama", 10751: "Family", 14: "Fantasy", 36: "History", 27: "Horror", 10402: "Music",
       9648: "Mystery", 10749: "Romance", 878: "Sci-Fi", 10770: "TV Movie", 53: "Thriller",
       10752: "War", 37: "Western", 10759: "Action & Adventure", 10762: "Kids", 10763: "News",
       10764: "Reality", 10765: "Sci-Fi & Fantasy", 10766: "Soap", 10767: "Talk", 10768: "War & Politics"}

_SS = [re.compile(p) for p in (r"第[一二三四五六七八九十百零\d]+[季期部]", r"[Ss](eason)?\s*\d+",
                               r"(Part|PART|part)\.?\s*\d+", r"(剧场版|OVA|OAD|特别篇|总集篇|番外篇)")]


def strip_season(s):
    for r in _SS:
        s = r.sub("", s)
    return re.sub(r"[／/].*$", "", s).strip()


def main():
    cfg_path = None
    for i, a in enumerate(sys.argv):
        if a == "--config" and i + 1 < len(sys.argv):
            cfg_path = sys.argv[i + 1]
    cfg = load_config(cfg_path)
    tcfg = cfg.get("tmdb", {})
    key = tcfg.get("api_key")
    if not key or key == "CHANGE_ME":
        print("Set tmdb.api_key in config.json (free: https://www.themoviedb.org/settings/api)")
        sys.exit(1)
    lang = tcfg.get("language", "zh-CN")
    workers = int(tcfg.get("workers", 12))
    catalog = load_json(cfg["_paths"]["catalog"])

    def search(q):
        qs = urllib.parse.urlencode({"api_key": key, "query": q, "language": lang, "include_adult": "true"})
        url = "https://api.themoviedb.org/3/search/multi?" + qs
        for _ in range(3):
            try:
                r = urllib.request.urlopen(url, timeout=25)
                d = json.loads(r.read().decode("utf-8"))
                cand = [x for x in d.get("results", []) if x.get("media_type") in ("tv", "movie")]
                if not cand:
                    return None
                pref = [x for x in cand if x.get("original_language") in ("ja", "zh")]
                return (pref or cand)[0]
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    time.sleep(2)
                    continue
                return None
            except Exception:
                time.sleep(0.6)
        return None

    results = [None] * len(catalog)
    cnt = {"n": 0, "m": 0}
    lock = threading.Lock()

    def work(idx):
        c = catalog[idx]
        try:
            m = search(strip_season(c["name"]))
        except Exception:
            m = None
        if m:
            rec = {"name": c["name"], "link": c.get("link"), "matched": True,
                   "tmdb_id": m.get("id"), "media_type": m.get("media_type"),
                   "original_name": m.get("original_name") or m.get("original_title"),
                   "original_language": m.get("original_language"),
                   "vote": m.get("vote_average"), "vote_count": m.get("vote_count"),
                   "popularity": m.get("popularity"),
                   "year": (m.get("first_air_date") or m.get("release_date") or "")[:4],
                   "genres": [GEN.get(g, str(g)) for g in (m.get("genre_ids") or [])],
                   "poster": ("https://image.tmdb.org/t/p/w500" + m["poster_path"]) if m.get("poster_path") else None}
        else:
            rec = {"name": c["name"], "link": c.get("link"), "matched": False}
        results[idx] = rec
        with lock:
            cnt["n"] += 1
            cnt["m"] += 1 if rec.get("matched") else 0
            if cnt["n"] % 200 == 0:
                print("progress %d/%d matched=%d" % (cnt["n"], len(catalog), cnt["m"]), flush=True)

    with ThreadPoolExecutor(max_workers=workers) as ex:
        list(ex.map(work, range(len(catalog))))

    save_json(results, cfg["_paths"]["catalog_tmdb"])
    print("DONE matched=%d/%d (%.0f%%) -> %s"
          % (cnt["m"], len(catalog), 100.0 * cnt["m"] / max(1, len(catalog)), cfg["_paths"]["catalog_tmdb"]))


if __name__ == "__main__":
    main()

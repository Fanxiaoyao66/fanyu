#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pull your watch history from Jellyfin -> watched.json (the taste source).

watched.json shape:
  {"series": [{"name","played","pct","unplayed","total","tmdb","genres","year"}, ...],
   "movies": [{"name","played","pct","tmdb","genres","year"}, ...]}

If you don't run Jellyfin, set taste_source.type='file' in config.json and hand-write
watched.json yourself (see examples/watched.sample.json) -- the rest of the pipeline
only needs name + played/pct.

Usage:  python3 src/jf_pull.py [--config config.json]
"""
import sys, os, json, time, urllib.request, urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from taste_core import load_config, save_json  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

AUTH = 'MediaBrowser Client="anime-taste", Device="cli", DeviceId="anime-taste-cli", Version="1.0"'


def main():
    cfg_path = None
    for i, a in enumerate(sys.argv):
        if a == "--config" and i + 1 < len(sys.argv):
            cfg_path = sys.argv[i + 1]
    cfg = load_config(cfg_path)
    src = cfg.get("taste_source", {})
    if src.get("type") != "jellyfin":
        print("taste_source.type is not 'jellyfin' -- nothing to pull. "
              "Provide %s yourself." % cfg["_paths"]["watched"])
        return
    jf = src["jellyfin"]
    base = jf["url"].rstrip("/")
    tv_types = set(jf.get("tv_library_types", ["tvshows"]))
    movie_types = set(jf.get("movie_library_types", ["movies"]))

    def req(path, method="GET", token=None, body=None, _tries=6):
        h = {"X-Emby-Authorization": AUTH, "Content-Type": "application/json"}
        if token:
            h["X-Emby-Token"] = token
        data = json.dumps(body).encode() if body is not None else None
        last = None
        for _i in range(_tries):  # transient Jellyfin 401/restart -> retry before giving up
            try:
                r = urllib.request.Request(base + path, data=data, headers=h, method=method)
                with urllib.request.urlopen(r, timeout=60) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except Exception as e:
                last = e
                if _i < _tries - 1:
                    time.sleep(min(5 * (_i + 1), 30))
        raise last

    auth = req("/Users/AuthenticateByName", "POST", body={"Username": jf["user"], "Pw": jf["password"]})
    token, uid = auth["AccessToken"], auth["User"]["Id"]
    fields = "Genres,ProductionYear,ProviderIds,RecursiveItemCount"
    out = {"series": [], "movies": []}

    for v in req("/Users/%s/Views" % uid, token=token)["Items"]:
        ctype = v.get("CollectionType")
        if ctype in tv_types:
            kind, bucket = "Series", "series"
        elif ctype in movie_types:
            kind, bucket = "Movie", "movies"
        else:
            continue
        q = urllib.parse.urlencode({"ParentId": v["Id"], "IncludeItemTypes": kind,
                                    "Recursive": "true", "Fields": fields, "Limit": "100000"})
        for it in req("/Users/%s/Items?%s" % (uid, q), token=token)["Items"]:
            ud = it.get("UserData", {})
            rec = {"name": it.get("Name"), "played": ud.get("Played"),
                   "pct": ud.get("PlayedPercentage"), "play_count": ud.get("PlayCount"),
                   "last": ud.get("LastPlayedDate"), "year": it.get("ProductionYear"),
                   "genres": it.get("Genres", []), "tmdb": it.get("ProviderIds", {}).get("Tmdb")}
            if kind == "Series":
                rec["unplayed"] = ud.get("UnplayedItemCount")
                rec["total"] = it.get("RecursiveItemCount")
            out[bucket].append(rec)

    save_json(out, cfg["_paths"]["watched"])
    sp = len([s for s in out["series"] if s["played"] or s.get("pct")])
    mp = len([m for m in out["movies"] if m["played"] or m.get("pct")])
    print("series: %d (%d watched) | movies: %d (%d watched) -> %s"
          % (len(out["series"]), sp, len(out["movies"]), mp, cfg["_paths"]["watched"]))


if __name__ == "__main__":
    main()

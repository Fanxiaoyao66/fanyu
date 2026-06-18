#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 2 - add AniList fine-grained tags/genres/score, keyed by the Japanese
`original_name` from stage 1. AniList has the most detailed anime tags anywhere and
needs no API key. Tags drive the whole recommender.

catalog_tmdb.json -> catalog_enriched.json (adds: al_score, al_genres, al_tags).

Gotchas handled: AniList returns data alongside a 404 when some batch aliases are null;
the User-Agent must look like a real browser; throttle to avoid 429.

Usually run on your LOCAL machine (AniList is reachable from most networks).

Usage:  python3 src/enrich_anilist.py [--config config.json]
"""
import sys, os, json, time, urllib.request, urllib.error

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from taste_core import load_config, load_json, save_json  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

FRAG = ("fragment F on Media { averageScore genres "
        "tags{ name rank isMediaSpoiler isGeneralSpoiler } title{ romaji native } }")


def main():
    cfg_path = None
    for i, a in enumerate(sys.argv):
        if a == "--config" and i + 1 < len(sys.argv):
            cfg_path = sys.argv[i + 1]
    cfg = load_config(cfg_path)
    acfg = cfg.get("anilist", {})
    ua = acfg.get("user_agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64)")
    rank_min = int(acfg.get("tag_rank_min", 50))
    batch = int(acfg.get("batch", 12))
    throttle = float(acfg.get("throttle_seconds", 0.8))
    db = load_json(cfg["_paths"]["catalog_tmdb"])

    def gql(query, variables):
        body = json.dumps({"query": query, "variables": variables}).encode("utf-8")
        req = urllib.request.Request("https://graphql.anilist.co/", data=body,
                                     headers={"Content-Type": "application/json",
                                              "Accept": "application/json", "User-Agent": ua})
        try:
            r = urllib.request.urlopen(req, timeout=60)
            return json.loads(r.read().decode("utf-8")).get("data") or {}
        except urllib.error.HTTPError as e:
            if e.code in (400, 404):  # data may ride alongside the error when an alias is null
                try:
                    return json.loads(e.read().decode("utf-8")).get("data") or {}
                except Exception:
                    return {}
            if e.code == 429:
                time.sleep(6)
                return gql(query, variables)
            return {}
        except Exception:
            return {}

    targets = [(i, e) for i, e in enumerate(db) if e.get("matched") and e.get("original_name")]
    hit = done = 0
    for st in range(0, len(targets), batch):
        chunk = targets[st:st + batch]
        aliases, variables = [], {}
        for j, (i, e) in enumerate(chunk):
            variables["q%d" % j] = e["original_name"]
            aliases.append("m%d: Media(search:$q%d, type:ANIME){ ...F }" % (j, j))
        decl = ",".join("$q%d:String" % j for j in range(len(chunk)))
        data = gql("query(%s){ %s } %s" % (decl, " ".join(aliases), FRAG), variables)
        for j, (i, e) in enumerate(chunk):
            m = data.get("m%d" % j)
            if m:
                hit += 1
                tags = [t["name"] for t in (m.get("tags") or [])
                        if not t.get("isMediaSpoiler") and not t.get("isGeneralSpoiler")
                        and (t.get("rank") or 0) >= rank_min]
                db[i]["al_score"] = m.get("averageScore")
                db[i]["al_genres"] = m.get("genres") or []
                db[i]["al_tags"] = tags
            done += 1
        if done % 240 == 0:
            print("anilist %d/%d hit=%d" % (done, len(targets), hit), flush=True)
        time.sleep(throttle)

    save_json(db, cfg["_paths"]["catalog_enriched"])
    print("DONE anilist hit=%d/%d (%.0f%%) -> %s"
          % (hit, len(targets), 100.0 * hit / max(1, len(targets)), cfg["_paths"]["catalog_enriched"]))


if __name__ == "__main__":
    main()

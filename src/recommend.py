#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 3 - score the enriched catalog against your taste profile and write a ranked
recommendations.json, split into your clusters. Excludes everything you've watched.

This is the deterministic core; an AI agent typically calls it, reads the top of each
cluster, applies final judgement + writes one-line reasons (see SKILL.md).

catalog_enriched.json + watched.json + taste_profile.json -> recommendations.json

Usage:  python3 src/recommend.py [--config config.json] [--top N]
"""
import sys, os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from taste_core import (load_config, load_json, save_json, norm, make_scorer,  # noqa: E402
                        watched_names, make_excluder)

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def build(cfg, top=20):
    db = load_json(cfg["_paths"]["catalog_enriched"])
    profile = load_json(cfg["_paths"]["taste_profile"])
    try:
        watched = load_json(cfg["_paths"]["watched"])
    except Exception:
        watched = {"series": [], "movies": []}
    score = make_scorer(profile)
    excluded = make_excluder(watched_names(watched, profile))
    owned = set(norm(s.get("name")) for s in watched.get("series", []) + watched.get("movies", []))

    rows = []
    for e in db:
        if not e.get("matched") or not (e.get("al_tags") or e.get("al_genres")):
            continue
        if excluded(e["name"]):
            continue
        total, cluster, sc = score(e)
        rows.append({"name": e["name"], "link": e.get("link"), "total": round(total, 1),
                     "cluster": cluster, "score": sc, "year": e.get("year"),
                     "poster": e.get("poster"), "original_name": e.get("original_name"),
                     "tags": (e.get("al_tags") or [])[:6], "owned": norm(e["name"]) in owned})
    rows.sort(key=lambda x: -x["total"])
    return rows, profile


def main():
    cfg_path, top = None, 20
    args = sys.argv[1:]
    for i, a in enumerate(args):
        if a == "--config" and i + 1 < len(args):
            cfg_path = args[i + 1]
        if a == "--top" and i + 1 < len(args):
            top = int(args[i + 1])
    cfg = load_config(cfg_path)
    rows, profile = build(cfg, top)
    save_json(rows, cfg["_paths"]["recommendations"])

    print("candidates (watched excluded, have tags or genres): %d -> %s"
          % (len(rows), cfg["_paths"]["recommendations"]))
    clusters = {k: v for k, v in profile.get("clusters", {}).items() if not k.startswith("_")}
    for ck, c in clusters.items():
        sub = [r for r in rows if r["cluster"] == ck][:top]
        print("\n==== %s %s  TOP%d ====" % (c.get("emoji", ""), c.get("label", ck), len(sub)))
        for r in sub:
            print("  %5.1f  s%-4s %-30s %s %s"
                  % (r["total"], r["score"], (r["name"] or "")[:30],
                     "[owned]" if r["owned"] else "       ", ",".join(r["tags"][:5])))


if __name__ == "__main__":
    main()

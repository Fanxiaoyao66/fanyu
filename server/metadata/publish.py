"""Produce and atomically swap a versioned, read-only overlay for the recommender."""

from sources import *
import math, statistics, hashlib, shutil
from collections import Counter

TODAY = dt.date.today()
DEST = Path("../anime_metadata_v4.json")


def fingerprint(e):
    return hashlib.sha256((e["name"] + "\0" + e["quark"]).encode()).hexdigest()


def stat(score, count, scale, day, scope="work"):
    score = float(score or 0)
    n = int(count or 0)
    if not (0 <= score <= scale and 0 <= n < 10**9):
        raise ValueError("invalid rating")
    return dict(score=score or None, n=n, scale=scale, date=day, scope=scope)


def aggregate(scores, match):
    # Equal access to the aggregate despite orders of magnitude of difference in site audience.
    # Series-level scores are a separate reference, never a second vote for a season.
    weights = {"anilist": 1, "mal": 1, "bangumi": 1.05, "tmdb": 0.56}
    points = []
    weights_used = []
    for k, v in scores.items():
        if not v["score"] or not v["n"] or v["scope"] in ("series", "segment"):
            continue
        n = v["n"]
        age = max(0, (TODAY - dt.date.fromisoformat(v["date"])).days)
        freshness = max(0.35, 2 ** (-max(0, age - 21) / 120))
        reliability = n / (n + (60 if k == "tmdb" else 100))
        weight = weights[k] * math.sqrt(reliability) * freshness
        points.append(70 + (v["score"] * 100 / v["scale"] - 70) * reliability)
        weights_used.append(weight)
    if not points:
        return None, 0, 0
    value = sum(s * w for s, w in zip(points, weights_used)) / sum(weights_used)
    disagreement = statistics.pstdev(points)
    cert = match * min(1, sum(weights_used) / 3.1) * max(0.5, 1 - max(disagreement - 4, 0) / 22)
    return round(value, 1), round(cert, 3), len(points)


def compile_record(q, ma, al, sem, versions, conf):
    key = str(q["bg"])
    mal = q.get("mal")
    ani = q.get("al")
    a = al.get(str(ani), {})
    m = ma.get(str(mal), {})
    if a.get("mal") and mal and int(a["mal"]) != int(mal):
        a = {}
        ani = None
    scores = {"bangumi": stat(q["score"], q["count"], 10, versions["bg"])}
    if q["bg"] in (247182, 600890):
        scores["bangumi"]["scope"] = "segment"
    if m:
        scores["mal"] = stat(m["score"], m["count"], 10, m["date"])
    if a:
        scores["anilist"] = stat(a["score"], a["count"], 100, a["date"])
    route = q["route"]
    tm = {}
    kind = None
    tid = None
    if route:
        kind, tid = route.split("/")[:2]
        assert kind in ("tv", "movie") and tid.isdigit()
        p = CACHE / (kind + "_" + tid + ".json")
        if p.exists():
            tm = read(p)
            if tm["genres"] and 16 not in tm["genres"]:
                tm = {}
                route = ""
                kind = tid = None
            else:
                scores["tmdb"] = stat(
                    tm["vote_average"],
                    tm["vote_count"],
                    10,
                    tm["checked"],
                    "series" if kind == "tv" else "work",
                )
    rating, certainty, n = aggregate(scores, conf)
    ai = sem.get(key, {})
    traits = ai.get("labels", {})
    out = dict(
        uid="bgm:" + key,
        bangumi_id=q["bg"],
        al_id=ani,
        mal_id=mal,
        tmdb_route=route,
        tmdb_id=int(tid) if tid else None,
        media_type=kind or ("movie" if q.get("fmt") == "movie" or q["platform"] == 3 else "tv"),
        canonical_name=q["cn"] or q["jp"],
        original_name=q["jp"],
        year=q["date"][:4] or a.get("year") or "",
        match_confidence=conf,
        ratings=scores,
        combined=rating,
        reliability=certainty,
        rating_sources=n,
        al_score=a.get("score"),
        al_tags=a.get("tags", []),
        al_genres=a.get("genres", []),
        al_source="anilist_weekly" if a else "unavailable",
        vote=tm.get("vote_average") or None,
        vote_count=tm.get("vote_count"),
        prequels=a.get("pre", []),
        content=ai.get("content", {}),
        ai_tags=traits,
        ai_inputs=ai.get("read", {}),
        ai_model=ai.get("model"),
        date=q["date"],
        sequel=bool(
            q["sn"] > 1
            or ("/season/" in route and not route.endswith("/season/1"))
            or any(al.get(str(v), {}).get("fmt") in ("TV", "TV_SHORT", "ONA") for v in a.get("pre", []))
        ),
        upcoming=a.get("status") == "NOT_YET_RELEASED" or q["date"][:10] > TODAY.isoformat(),
        genres=["动画"] if 16 in tm.get("genres", []) else [],
        original_language=tm.get("original_language"),
    )
    if tm.get("poster_path"):
        out["poster"] = "https://image.tmdb.org/t/p/w500" + tm["poster_path"]
    return out


def publish(live=False):
    raw = catalog()
    matched = read("match.json")
    s = read("selected.json")
    ver = read("versions.json")
    ma = read("mal.json")
    al = read("recent.json")
    sem = read("semantic.json")
    assert len(raw) == len(matched) > 0
    out = {}
    hold = []
    works = {}
    for e, r in zip(raw, matched):
        assert e["name"] == r["name"]
        code = fingerprint(e)
        if not r.get("bg"):
            hold.append(dict(name=e["name"], options=r.get("options", [])))
            out[code] = dict(hold=True, resource_id="resource:" + code[:20])
            continue
        q = s[str(r["bg"])]
        w = compile_record(q, ma, al, sem, ver, r["conf"])
        w["why"] = r["why"]
        out[code] = w
        works[w["uid"]] = w
    assert len(out) == len(raw)
    vals = list(works.values())
    metrics = dict(
        entries=len(raw),
        matched=len(raw) - len(hold),
        works=len(works),
        hold=len(hold),
        four_ids=sum(all(w.get(t) for t in ("mal_id", "al_id", "bangumi_id", "tmdb_id")) for w in vals),
        rated=sum(w["combined"] != None for w in vals),
        multi=sum(w["rating_sources"] >= 2 for w in vals),
        scores={
            k: sum(bool(w["ratings"].get(k, {}).get("score") and w["ratings"][k]["n"]) for w in vals)
            for k in ("mal", "anilist", "tmdb", "bangumi")
        },
        complete_scores=sum(
            all(
                w["ratings"].get(k, {}).get("score") and w["ratings"][k]["n"]
                for k in ("mal", "anilist", "tmdb", "bangumi")
            )
            for w in vals
        ),
        ai_labeled=sum(bool(w["ai_tags"]) for w in vals),
        documents={k: sum(w["ai_inputs"].get(k, 0) for w in vals) for k in ("s", "c", "r")},
        covered={k: sum(bool(w["ai_inputs"].get(k, 0)) for w in vals) for k in ("s", "c", "r")},
        all_inputs=sum(all(w["ai_inputs"].get(k) for k in ("s", "c", "r")) for w in vals),
    )
    print(metrics, flush=True)
    assert vals and all(w["content"] and w["ai_model"] for w in vals)
    document = dict(
        schema=4,
        created=dt.datetime.now().isoformat(timespec="seconds"),
        versions=ver,
        metrics=metrics,
        records=out,
        hold=hold,
    )
    if live:
        if DEST.exists():
            old = read(DEST)
            for k in ("four_ids", "multi", "ai_labeled", "complete_scores"):
                if not old.get("starter"):
                    assert metrics[k] >= old["metrics"][k] * 0.93, ("coverage regression", k)
            save("previous.json", old)
        save(DEST, document)
    else:
        save("preview.json", document)


if __name__ == "__main__":
    publish("--live" in sys.argv)

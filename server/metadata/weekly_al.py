"""Read published AniList weekly tables without enabling SQL extensions / external access."""

from sources import *


import duckdb


def extract(src="week.duckdb"):
    c = duckdb.connect(
        src,
        read_only=True,
        config={
            "enable_external_access": False,
            "threads": 1,
            "allow_unsigned_extensions": False,
            "memory_limit": "400MB",
        },
    )
    data = {}
    r = c.execute("select id,payload,indexed_at from public.anilist_catalog")
    while chunk := r.fetchmany(128):
        for k, p, updated in chunk:
            j = json.loads(p)
            score = j.get("averageScore")
            n = sum(d["amount"] for d in (j.get("stats") or {}).get("scoreDistribution", []) or [])
            assert n >= 0 and (score is None or 0 <= score <= 100)
            tags = sorted(
                (
                    t
                    for t in j["tags"]
                    if not t.get("isMediaSpoiler")
                    and not t.get("isGeneralSpoiler")
                    and (t.get("rank") or 0) >= 55
                ),
                key=lambda t: -t["rank"],
            )
            prev = [
                int(q["node"]["id"])
                for q in (j.get("relations") or {}).get("edges", [])
                if q.get("relationType") == "PREQUEL" and (q.get("node") or {}).get("type") == "ANIME"
            ]
            data[str(k)] = dict(
                mal=j.get("idMal"),
                jp=j["title"]["native"],
                name=j["title"]["romaji"],
                year=str((j.get("startDate") or {}).get("year") or ""),
                score=score,
                count=n,
                genres=j["genres"],
                tags=[t["name"] for t in tags][:32],
                pre=prev,
                fmt=j["format"],
                status=j["status"],
                date=updated.date().isoformat(),
                provider="weekly",
            )
    c.close()
    assert len(data) > 12000 and sum(bool(v["count"]) for v in data.values()) > 7000
    save("recent.json", data)
    print("weekly", len(data))


if __name__ == "__main__":
    extract()

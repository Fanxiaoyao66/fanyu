"""Build the MyAnimeList score index from the public SQLite snapshot and daily delta."""

from sources import *
import sqlite3


def mal_index():
    c = sqlite3.connect("file:mal.db?mode=ro&immutable=1", uri=True)
    c.execute("pragma trusted_schema=off")
    assert c.execute("pragma quick_check").fetchone()[0] == "ok"
    data = {
        str(i): dict(
            score=s, count=n, title=title, year=y, al=a, date=dt.date.fromtimestamp(u).isoformat()
        )
        for i, a, title, s, n, y, u in c.execute(
            "select mal_id,anilist_id,title,score,scored_by,season_year,updated_at from anime_catalog"
        )
    }
    c.close()
    delta = read("delta.json")
    for q in delta["items"]:
        k = str(q["mal_id"])
        if k in data:
            date = dt.date.fromtimestamp(delta["delta_epoch"]).isoformat()
            if date >= data[k]["date"]:
                data[k].update(score=q["score"], count=q["scored_by"], date=date)
    assert len(data) > 20000
    save("mal.json", data)
    print("MAL", len(data))


if __name__ == "__main__":
    mal_index()

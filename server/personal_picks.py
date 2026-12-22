"""Compute an ordered list of public IDs. No transfer, availability probing or push."""

from anime_reco import make_model, load_state
from settings import PR
from shelf_sync import write
from shelf_match import read


def run():
    model = make_model(load_state())
    marked = read(PR / "personal.json").get("manual", {})
    picks = model.rank(48)
    ids = []
    for row in picks:
        k = row.get("bangumi_id")
        if k and str(k) not in marked and k not in ids:
            ids.append(k)
    write(PR / "picks.json", {"ids": ids[:24]})


if __name__ == "__main__":
    run()

"""Exercise the actual private action, catalog, re-index and revoke paths in a scratch library."""

import gzip
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch


@unittest.skipUnless(sys.version_info >= (3, 11), "Managed Docker runtime")
class ManualReviewTests(unittest.TestCase):
    def test_private_confirmation_lifecycle(self):
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("FANYU_", "JELLYFIN_", "TMDB_"))
        }
        with tempfile.TemporaryDirectory() as home:
            env["FANYU_HOME"] = home
            subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-X",
                    "utf8",
                    str(Path(__file__).resolve()),
                    "--fixture",
                ],
                cwd=home,
                env=env,
                timeout=30,
                check=True,
            )


def exercise():
    assert Path(os.environ["FANYU_HOME"]).resolve() == Path.cwd().resolve()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
    import shelf_manual as m
    import shelf_index as index
    import shelf_match as match
    import shelf_review as review
    import shelf_sync as sync
    from shelf_jobs import manual_folder
    from shelf_links import ref
    from shelf_wait import Reject

    root, site, data = match.PR, match.SITE, match.DATA
    home = root.parent / "inventory"
    for d in (root, site, data / "anime-meta", home):
        d.mkdir(parents=True)

    def put(p, obj):
        p.write_bytes(m.packed(obj))

    link = "https://pan.quark.cn/s/" + "TEST00000001"
    code = ref(link)
    folder = "private/特典"
    movie = "movie A <1>.mkv"
    files = [[movie, 55000000], ["OAD 03.mkv", 40000000], ["OAD 05.mkv", 57000000]]
    refs = [
        dict(
            path=folder, code=code, name=n, size=size, fp=ref(folder + "\0" + n + "\0" + str(size))
        )
        for n, size in files
    ]
    key = ("38", 0, "特别篇待核对")
    cid = review.case_id(key)
    candidate = dict(
        id="123",
        al=33,
        mal=44,
        bg=123,
        title="补篇",
        year=2020,
        type="OVA",
        episodes=2,
        level="strong",
    )
    ev = dict(owner="38", type="OVA", season=0, files=refs, candidates=[candidate])
    series = dict(review=[key], reviewEvidence={cid: ev})
    put(root / "series.json", series)
    put(root / "personal.json", {"jobs": {}})
    put(data / "anime_catalog_enriched.json", [dict(name="示例", quark=link)])
    put(data / "anime_metadata_v4.json", dict(records={}))
    put(data / "anime-meta/selected.json", {})
    inventory = home / (code + ".json")
    put(inventory, dict(folders={folder: files}))
    base = dict(
        n="示例", id=38, j="", alt=[], ids=[1, 2, 38, "tv/123"], fmt="TV", t={}, r=[], year="", ep=5
    )

    def page(a):
        return index.public(dict(items=[base.copy()], metrics={}), a, {}, set())

    original = page(series)
    (site / "catalog.js").write_bytes(b"window.SHELF=" + m.packed(original) + b";")
    state = SimpleNamespace(
        idx=match.catalog(),
        key="local-test",
        restarting=False,
        scanlock=threading.Lock(),
        mutex=threading.RLock(),
        previews={},
        current={"jobs": {}},
        pending=threading.Event(),
    )

    def api(action, **kw):
        status, body = sync.State.action(state, dict(action=action, key=state.key, **kw))
        assert status == 200
        return body

    check = unittest.TestCase()
    for action in ("manualReview", "manualList", "manualConfirm", "manualUndo"):
        assert sync.State.action(state, dict(action=action, key="wrong"))[0] == 401
    detail = api("manualReview", caseId=cid)
    assert (
        detail["files"][0]["name"] == movie and link not in str(detail) and code not in str(detail)
    )
    picked = [dict(id=detail["files"][i]["id"], episode=n) for i, n in ((1, 3), (2, 5))]
    req = dict(caseId=cid, revision=detail["revision"], candidateId="123", files=picked)
    for wrong in (
        dict(candidateId="unknown"),
        dict(files=[dict(id="bogus", episode=1)]),
        dict(files=[picked[0], picked[0]]),
        dict(files=[picked[0], dict(picked[1], episode=3)]),
        dict(type="MOVIE"),
        dict(season=1),
        dict(title="<script>"),
        dict(revision="old"),
    ):
        with check.assertRaises(Reject):
            api("manualConfirm", **{**req, **wrong})
    put(inventory, dict(folders={folder: files[:1]}))
    with check.assertRaises(Reject):
        api("manualConfirm", **req)
    put(inventory, dict(folders={folder: files}))
    with patch.object(match, "catalog", side_effect=RuntimeError("index failed")):
        with check.assertRaises(RuntimeError):
            api("manualConfirm", **req)
    assert not m.ledger() and not (site / "catalog.js.gz").exists()
    uid = str(api("manualConfirm", **req)["id"])
    x = state.idx[uid]
    assert x["manualEpisodes"] == [3, 5] and x["sn"] == 0 and x["tid"] is None
    assert x["proof"] == {code: {refs[1]["fp"]: 3, refs[2]["fp"]: 5}}
    assert not state.current["jobs"]
    buf = (site / "catalog.js").read_bytes()
    assert gzip.decompress((site / "catalog.js.gz").read_bytes()) == buf
    for secret in (link, code, folder, "OAD 03.mkv", x["manualKey"], "reviewEvidence"):
        assert secret.encode() not in buf
    with check.assertRaises(Reject):
        api("manualConfirm", **req)
    detail = api("manualReview", caseId=cid)
    assert [v["available"] for v in detail["files"]] == [True, False, False]
    assert len(page(series)["discovery"]["review"]) == 1
    # A partial group can be resolved in a second operation.
    movie_id = str(
        api(
            "manualConfirm",
            caseId=cid,
            revision=detail["revision"],
            type="MOVIE",
            season=0,
            title="同名影片",
            files=[dict(id=detail["files"][0]["id"], episode=1)],
        )["id"]
    )
    assert state.idx[movie_id]["movie"] and not page(series)["discovery"]["review"]
    # Later scans may disagree with or drop the original case. Both decisions still survive.
    changed = page(dict(review=[], reviewEvidence={}))
    assert len(changed["items"]) == 3 and changed["discovery"]["manualCount"] == 2
    fname = manual_folder(x)
    episodes = [
        dict(
            Id=str(i),
            Name="Ep",
            SeriesId="s",
            ParentIndexNumber=0,
            IndexNumber=i,
            UserData=dict(Played=True),
        )
        for i in (1, 3, 4, 5)
    ]
    library = match.mapped(
        state.idx, [], [dict(Id="s", Name="示例", Path="/tv/" + fname)], episodes
    )[0]
    assert library[uid]["done"] and library[uid]["count"] == 2
    put(inventory, dict(folders={folder: files[:1]}))
    changed = page(series)
    missing = next(item for item in changed["items"] if str(item["id"]) == uid)
    assert missing["infoOnly"] and missing["manualUnavailable"]
    assert not match.catalog()[uid]["candidates"] and not match.catalog()[uid]["proof"]
    assert len(api("manualList")["items"]) == 2
    state.current["jobs"][uid] = dict(stage="running")
    with check.assertRaises(Reject):
        api("manualUndo", decisionId=x["manualKey"])
    state.current["jobs"].clear()
    for row in api("manualList")["items"]:
        api("manualUndo", decisionId=row["decisionId"])
    assert not m.ledger() and list(state.idx) == ["38"]
    assert not page(series)["items"][0].get("seriesKey")


if __name__ == "__main__" and "--fixture" in sys.argv:
    exercise()

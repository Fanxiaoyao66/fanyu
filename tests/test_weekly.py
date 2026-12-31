"""Offline weekly import and recovery against a throwaway starter catalog."""

from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.version_info >= (3, 11), "Managed Docker runtime")
class WeeklyTests(unittest.TestCase):
    def test_isolated_catalog(self):
        clean = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("FANYU_", "JELLYFIN_", "TMDB_"))
        }
        with tempfile.TemporaryDirectory() as home:
            clean.update(FANYU_HOME=home, FANYU_MANAGED="1", PYTHONUTF8="1")
            subprocess.run(
                [sys.executable, str(Path(__file__).resolve()), "--fixture"],
                env=clean,
                timeout=65,
                check=True,
            )


def check():
    import datetime, gzip, threading, time
    from unittest.mock import patch

    sys.path.insert(0, str(ROOT / "server"))
    import fanyu
    import kdocs_sync as sync
    import kdocs_catalog as catalog
    import shelf_history as h
    import shelf_match
    from kdocs_merge import URL, TitleIndex
    from shelf_wait import Reject
    from maintenance import Maintenance

    fanyu.initialize()
    state = fanyu.State()
    original = h.read(h.CAT)
    seed = next(v for v in original if h.read(h.OVER)["records"].get(h.fp(v), {}).get("uid"))
    seed_key = h.read(h.OVER)["records"][h.fp(seed)]["bangumi_id"]
    original_keys = set(shelf_match.catalog())
    monday = int(datetime.datetime(2025, 1, 6, 3, 30, tzinfo=h.ZONE).timestamp())
    assert h.next_run(monday - 1) == monday and h.next_run(monday) == monday + 7 * 86400
    assert h.calendar(monday - 12601) == "2024-12-30" and h.calendar(monday - 12600) == "2025-01-06"
    with h.connect() as db:
        rid = h.begin(db, "weekly", ts=monday)
        h.finish(db, rid, "failed", "test", monday + 20)
        assert sync.scheduled_at(db, monday + 60) == monday + 3620

    def link(n):
        return f"https://pan.quark.cn/s/TEST{n:08d}"

    rows = [[v["name"], v["quark"]] for v in original]
    rows.extend(
        [
            ["Example season 2", link(1)],
            [seed["name"], link(2)],
            ["Shared 1", link(3)],
            ["Shared 2", link(3)],
        ]
    )
    source = dict(
        url=URL,
        title="日漫番剧分享",
        time=int(time.time()),
        complete=True,
        headings=["A", "Z"] + [str(i) + "月番剧" for i in range(45)],
        rows=rows,
    )
    index = TitleIndex(
        {
            "items": [
                dict(
                    title="Example season 2",
                    type="tv",
                    begin="2026-07-01",
                    sites=[
                        dict(site="bangumi", id=123456789),
                        dict(site="aniList", id=987654),
                        dict(site="tmdb", id="tv/987654/season/2"),
                    ],
                )
            ]
        }
    )
    sync.fetch = lambda: source
    sync.identities = lambda: index
    sync.enrich = lambda ids: {
        987654: {"coverImage": {"large": "https://s4.anilist.co/cover.jpg"}, "episodes": 12}
    }

    def run(kind="manual", target=None):
        rid = sync.start(kind, target)
        sync.execute(state, rid, kind, target, lambda _: None)
        return rid

    def reject(fn):
        try:
            fn()
        except Reject:
            return
        raise AssertionError("Expected rejection")

    owner = type(
        "Owner",
        (),
        {
            "config": {"kdocs": True, "scan": False, "refresh": False, "recommend": False},
            "state": state,
            "restarting": False,
        },
    )()
    owner.jobs = Maintenance(owner)
    state.manager = owner
    assert state.action({"action": "catalogHistory"})[0] == 401
    reject(lambda: state.action(dict(action="catalogRollback", run=1, key=state.key)))
    with patch.object(sync, "fetch", return_value={**source, "rows": rows[:40]}):
        reject(run)
    assert h.read(h.CAT) == original
    before = {p: p.read_bytes() for p in catalog.FILES}
    real = catalog.put

    def fail_once(p, raw):
        if p == h.OVER and raw != before[p]:
            raise OSError("simulated write failure")
        real(p, raw)

    with patch.object(catalog, "put", side_effect=fail_once):
        reject(run)
    assert all(p.read_bytes() == b for p, b in before.items())
    assert not catalog.PUBLISHING.exists()
    # Exercise the scheduler itself without any wall-clock sleep or external HTTP.
    workers = []
    real_thread = threading.Thread

    def capture_worker(*args, **kwargs):
        worker = real_thread(*args, **kwargs)
        workers.append(worker)
        return worker

    with patch.object(owner.jobs.closed, "wait", side_effect=[False, True]):
        with patch("maintenance.threading.Thread", side_effect=capture_worker):
            owner.jobs.schedule()
    assert len(workers) == 1, "expected exactly one weekly catch-up"
    workers[0].join(timeout=15)
    assert not workers[0].is_alive() and not owner.jobs.running
    assert owner.jobs.results["kdocs"]["ok"]
    history = sync.history({}, True)
    success = history["runs"][0]
    assert success["kind"] == "weekly"
    number = success["id"]
    assert history["counts"] == dict(added=1, sources=1, expired=0, review=1, undo=0)
    assert history["next"] == h.next_run()
    assert history["items"][0]["id"] == 123456789
    assert "quark.cn" not in str(history)
    idx = shelf_match.catalog()
    assert link(2) in [r["quark"] for r in idx[str(seed_key)]["candidates"]]
    assert idx["123456789"]["season"] == 2
    assert state.idx["123456789"]["season"] == 2
    assert "quark.cn" not in catalog.PAGE.read_text("utf8")
    assert (
        gzip.decompress((catalog.SITE / "catalog.js.gz").read_bytes()) == catalog.PAGE.read_bytes()
    )
    assert not state.current["jobs"]
    run()
    catalog.initialize()
    assert sync.history({}, False)["counts"]["added"] == 1
    assert sync.history({}, False)["runs"][0]["counts"]["added"] == 0
    assert sync.history({}, False)["next"] is None
    assert sync.history({"week": "2025-01-06"}, True)["runs"][0]["status"] == "failed"
    run("rollback", number)
    assert set(state.idx) == original_keys
    reject(lambda: sync.start("rollback", number))
    assert set(shelf_match.catalog()) == original_keys and h.read(h.CAT) == original
    assert sync.history({}, True)["counts"]["added"] == 0
    assert sync.history({"run": number}, True)["counts"]["added"] == 1
    sync.start("manual")
    reject(lambda: sync.start("manual"))
    catalog.initialize()
    assert sync.history({}, True)["runs"][0]["status"] == "failed"


if __name__ == "__main__" and "--fixture" in sys.argv:
    check()

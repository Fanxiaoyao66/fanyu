"""Exercise split-release evidence using temporary inventory and TMDB snapshots."""

from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


def local_module(name):
    path = Path(__file__).resolve().parents[1] / "server" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def store(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


class SegmentEvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name).resolve()
        settings = SimpleNamespace(
            DATA=home / "data",
            PR=home / "private",
            TV=home / "tv",
            MOV=home / "movies",
            STORE=home,
            APP=home,
            CONTAINER=False,
            DOWNLOADS=False,
            EMBEDDED=True,
            quark_cmd=Mock(side_effect=AssertionError("unexpected worker call")),
        )
        isolated = patch.dict(
            sys.modules,
            {
                "settings": settings,
                "shelf_wait": SimpleNamespace(Reject=ValueError),
            },
        )
        isolated.start()
        self.addCleanup(isolated.stop)
        for name in (
            "shelf_match",
            "shelf_links",
            "shelf_quality",
            "shelf_seasons",
            "link_audit",
            "download_guard",
            "shelf_jobs",
            "shelf_episodes",
        ):
            local_module(name)
        self.manual = local_module("shelf_manual")
        self.audit = local_module("shelf_audit")
        self.audit.load = Mock(return_value={})
        self.segments = local_module("shelf_segments")
        self.ref = sys.modules["shelf_links"].ref
        self.cache = settings.DATA / "anime-meta" / "cache" / "tv_600.json"
        self.cache.parent.mkdir(parents=True)
        store(self.cache, {"seasons": [[1, "2020", 20], [2, "2021", 6]]})
        # These strings are opaque lookup keys. No share client is imported.
        self.urls = {self.ref(v): v for v in ("offline-A", "offline-B", "offline-C")}
        self.a, self.b, self.c = self.urls
        self.inv = self.manual.Inventory(self.urls)
        self.inv.home.mkdir()
        self.folder = "星海纪事/第二季"
        self.idx, self.refs, self.sources, self.ledger = {}, {}, {}, {}
        self.add_work("20", first=4)

    def add_work(self, key, first, total=3, season=2):
        route = f"tv/600/season/{season}"
        if first > 1:
            route += f"/episode/{first}"
        self.idx[key] = dict(
            id=int(key),
            n=f"星海纪事 {key}",
            ids=[1000 + int(key), 2000, int(key), route],
            partStart=first,
            ep=total,
            fmt="TV",
            conf=0.95,
            seasonNo=season,
            infoOnly=True,
            coverage=[99],
            shareCount=99,
        )
        self.refs[key] = dict(
            root="tv/600", season=season, segment=True, type="TV", refs={}
        )
        self.sources[key] = []

    def evidence(self, code, key, name, number, size=100000000):
        p = self.inv.home / (code + ".json")
        current = (
            json.loads(p.read_bytes()) if p.exists() else {"folders": {self.folder: []}}
        )
        current["folders"][self.folder].append([name, size])
        store(p, current)
        fp = self.ref(self.folder + "\0" + name + "\0" + str(size))
        group = self.refs[key]["refs"].setdefault(code, dict(files={}, eps=[]))
        group["files"][fp] = number
        group["eps"] = sorted(set(group["files"].values()))
        return fp

    def project(self, public=False, audit_db=None):
        kw = {} if public else dict(urls=self.urls, sources=self.sources)
        self.segments.apply(
            self.idx,
            {"refs": self.refs},
            self.ledger,
            self.inv,
            audit_db=audit_db,
            **kw,
        )
        return self.idx["20"]

    def private_work(self):
        row = self.project()
        return dict(
            row,
            candidates=self.sources["20"],
            tid="600",
            sn=2,
            season=2,
            movie=False,
            first=4,
        )

    def assert_unavailable(self, x):
        self.assertTrue(x.get("infoOnly"))
        self.assertEqual((x["coverage"], x["shareCount"]), ([], 0))
        self.assertFalse(x.get("proof"))

    def test_shared_inventory_merges_existing_sources_but_never_falls_back_to_unscoped_shares(
        self,
    ):
        a4 = self.evidence(self.a, "20", "S02E04.mkv", 1)
        a4b = self.evidence(self.a, "20", "S02E04.2160p.mp4", 1)
        b2 = self.evidence(self.b, "20", "02.mkv", 2)
        b6 = self.evidence(self.b, "20", "S02E06.MKV", 3)
        self.sources["20"] = [
            dict(
                quark=self.urls[self.c],
                name="未核对",
                kdocs_alternates=[self.urls[self.a]],
            ),
            dict(
                quark=self.urls[self.a],
                name="原片名",
                kdocs_alternates=[self.urls[self.c]],
            ),
        ]
        public = deepcopy(self.project(public=True))
        self.assertNotIn("proof", public)
        x = self.private_work()
        self.assertFalse(x.get("infoOnly"))
        self.assertTrue(x["segment"])
        self.assertEqual((x["seasonNo"], x["partStart"]), (2, 4))
        self.assertEqual((public["coverage"], public["shareCount"]), ([1, 2, 3], 2))
        self.assertEqual((x["coverage"], x["shareCount"]), ([1, 2, 3], 2))
        self.assertEqual(x["proof"], {self.a: {a4: 1, a4b: 1}, self.b: {b2: 2, b6: 3}})
        self.assertEqual(
            x["candidates"],
            [
                dict(quark=self.urls[self.a], name="原片名"),
                dict(quark=self.urls[self.b], name=x["n"]),
            ],
        )
        self.segments.require_proof(x)

    def test_two_adjacent_parts_one_share_has_disjoint_file_bindings(self):
        self.add_work("10", first=1)
        left = self.evidence(self.a, "10", "S02E03.mkv", 3)
        right = self.evidence(self.a, "20", "S02E04.mkv", 1)
        self.project()
        self.assertEqual(self.idx["10"]["proof"], {self.a: {left: 3}})
        self.assertEqual(self.idx["20"]["proof"], {self.a: {right: 1}})
        self.assertEqual(self.idx["10"]["coverage"], [3])
        self.assertEqual(self.idx["20"]["coverage"], [1])

    def test_reviewed_files_on_an_existing_share_require_the_same_identity_and_live_inventory(
        self,
    ):
        base = self.evidence(self.a, "20", "S02E04.mkv", 1)
        self.idx["20"]["audit"] = {"kind": "known"}
        db = {"works": {}, "files": {}}
        info = self.refs["20"]["refs"][self.a]

        def reviewed(name, n, al=1020):
            fp = self.evidence(self.a, "20", name, n)
            del info["files"][fp]
            info["eps"] = [1]
            row = dict(
                code=self.a,
                fp=fp,
                path=self.folder,
                name=name,
                size=100000000,
                episode=n,
                al=al,
                status="known",
                target="20",
            )
            db["files"][self.audit.uid(row)] = row
            return fp

        valid = reviewed("S02E05.mkv", 2)
        reviewed("S02E06.mkv", 3, al=9999)
        reviewed("S03E06.mp4", 3)
        reviewed("S02E06.zip", 3)
        self.idx["20"].update(auditProof={self.a: {valid: 2}}, auditOnlyCodes=[self.a])
        self.assertEqual(self.project(public=True, audit_db=db)["coverage"], [1, 2])
        row = self.project(audit_db=db)
        self.assertEqual(row["proof"], {self.a: {base: 1, valid: 2}})
        self.assertEqual(row["shareCount"], 1)
        self.assertFalse(row.get("auditProof"))
        self.assertFalse(row.get("auditOnlyCodes"))
        self.audit.load.assert_not_called()
        self.ledger["manual"] = {"files": [{"code": self.a, "fp": valid}]}
        self.assertEqual(self.project(audit_db=db)["proof"], {self.a: {base: 1}})
        self.ledger.clear()
        self.inv.inactive.add(self.a)
        self.assert_unavailable(self.project(audit_db=db))

    def test_overlapping_episode_ranges_reject_both_parts_even_with_distinct_files(
        self,
    ):
        self.add_work("10", first=1, total=4)
        self.evidence(self.a, "10", "S02E01.mkv", 1)
        self.evidence(self.b, "20", "S02E06.mkv", 3)
        self.project()
        for item in self.idx.values():
            self.assert_unavailable(item)

    def test_same_file_claimed_by_another_work_is_filtered_without_losing_other_versions(
        self,
    ):
        disputed = self.evidence(self.a, "20", "S02E04.mkv", 1)
        clean = self.evidence(self.a, "20", "S02E05.mkv", 2)
        self.refs["other"] = {"refs": {self.a: {"files": {disputed: 4}, "eps": [4]}}}
        x = self.project()
        self.assertEqual(x["proof"], {self.a: {clean: 2}})
        self.assertEqual(x["coverage"], [2])

    def test_manual_claim_wins_and_reprojection_drops_the_previous_proof(self):
        fp = self.evidence(self.a, "20", "S02E04.mkv", 1)
        x = self.private_work()
        self.segments.require_proof(x)
        self.ledger["manual"] = {"files": [{"code": self.a, "fp": fp}]}
        x = self.private_work()
        self.assert_unavailable(x)
        with self.assertRaises(ValueError):
            self.segments.require_proof(x)

    def test_inactive_missing_partial_corrupt_or_replaced_inventory_revokes_access(
        self,
    ):
        self.evidence(self.a, "20", "S02E04.mkv", 1)
        p = self.inv.home / (self.a + ".json")
        original = json.loads(p.read_bytes())
        self.inv.inactive.add(self.a)
        self.assert_unavailable(self.project())
        self.inv.inactive.clear()
        self.inv.known = set()
        self.assert_unavailable(self.project())
        self.inv.known = self.urls
        store(p, dict(original, partial=True))
        self.assert_unavailable(self.project())
        store(p, {"folders": {self.folder: [["S02E04.mkv", 90000000]]}})
        self.assert_unavailable(self.project())
        store(p, {"folders": {"不同目录": [["S02E04.mkv", 100000000]]}})
        self.assert_unavailable(self.project())
        p.write_text("{", encoding="utf8")
        self.assert_unavailable(self.project())
        p.unlink()
        self.assert_unavailable(self.project())
        store(p, original)
        self.assertEqual(self.project()["coverage"], [1])

    def test_wrong_episode_non_video_empty_file_and_invalid_logical_numbers_are_not_evidence(
        self,
    ):
        for name, number, size in (
            ("S02E05.mkv", 1, 65000000),
            ("S03E04.mkv", 1, 65000000),
            ("S02E04.zip", 1, 70000000),
            ("S02E04.exe", 1, 70000000),
            ("S02E04.srt", 1, 1200),
            ("S02E04.mkv", 1, 0),
            ("01.mp4", True, 50000000),
            ("04.mkv", 4, 80000000),
            ("00.mkv", 0, 80000000),
        ):
            self.evidence(self.a, "20", name, number, size)
        self.assert_unavailable(self.project())

    def test_unknown_tmdb_season_or_run_beyond_its_last_episode_stays_read_only(self):
        self.evidence(self.a, "20", "04.mkv", 1)
        for seasons in ([], [[1, "2020", 36]], [[2, "2021", 5]], [[2, "2021", "6"]]):
            with self.subTest(seasons=seasons):
                store(self.cache, dict(seasons=seasons))
                self.assert_unavailable(self.project())
        self.cache.unlink()
        self.assert_unavailable(self.project())

    def test_broken_identity_or_weak_match_revokes_coverage(self):
        self.evidence(self.a, "20", "S02E04.mkv", 1)
        item, reference = deepcopy(self.idx["20"]), deepcopy(self.refs["20"])
        for change, rec_change in (
            ({"partStart": 5}, {}),
            ({"conf": 0.59}, {}),
            ({"fmt": "MOVIE"}, {}),
            ({"ids": [1, 2, 3, "movie/600"]}, {}),
            ({"ep": True}, {}),
            ({}, {"root": "tv/601"}),
            ({}, {"season": 1}),
            ({}, {"type": "OVA"}),
            ({"segment": True}, {"segment": False}),
        ):
            with self.subTest(item=change, ref=rec_change):
                self.idx["20"] = dict(item, **change)
                self.refs["20"] = dict(reference, **rec_change)
                self.assert_unavailable(self.project())

    def test_manual_and_isolated_items_are_not_reclassified(self):
        self.evidence(self.a, "20", "04.mkv", 1)
        for key in ("manualConfirmed", "verifiedExtra", "auditOnly"):
            with self.subTest(key=key):
                x = dict(
                    self.idx["20"], **{key: True}, proof={"unchanged": {}}, coverage=[2]
                )
                expected = deepcopy(x)
                self.idx["20"] = x
                self.assertEqual(self.project(), expected)
                x.pop(key)

    def test_worker_rechecks_tmdb_identity_and_first_candidate_proof(self):
        self.evidence(self.a, "20", "S02E04.mkv", 1)
        x = self.private_work()
        self.segments.require_proof(x)
        for change in (
            {"infoOnly": True},
            {"movie": True},
            {"tid": "601"},
            {"sn": 1},
            {"season": 3},
            {"first": 5},
            {"coverage": []},
            {"proof": {}},
            {"candidates": []},
            {"proof": {self.a: {}}},
            {"ids": [None, None, 20, "movie/600"]},
            {"candidates": [dict(quark=self.urls[self.b]), *x["candidates"]]},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.segments.require_proof(dict(x, **change))


if __name__ == "__main__":
    unittest.main()

"""Exercise season discovery and candidate numbering without reading a real library."""

from copy import deepcopy
import importlib.util
from pathlib import Path
import re
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch


def load_server(name):
    path = Path(__file__).resolve().parents[1] / "server" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


seasons = load_server("shelf_seasons")


class SeasonRules(unittest.TestCase):
    def test_absolute_numbers_preserve_order_gaps_and_versions(self):
        pairs = [(36, "end"), (14, "1080p"), (14, "4K")]
        self.assertEqual(
            seasons.local_numbers(pairs, 24, 12), [(24, "end"), (2, "1080p"), (2, "4K")]
        )
        self.assertEqual(pairs[1], (14, "1080p"))
        local = [(1, "a"), (14, "b"), (24, "c")]
        self.assertEqual(seasons.local_numbers(local, 24, 12), local)
        self.assertEqual(seasons.local_numbers(pairs, None, 12), pairs)
        self.assertEqual(seasons.local_numbers(pairs, 24, 0), pairs)
        self.assertEqual(seasons.local_numbers([], 24, 12), [])

    def test_overlap_mixed_ranges_and_conflicting_tails(self):
        for numbers in ((13,), (14, 24), (1, 25), (13, 37), (0, 1), (-1, 12)):
            with self.subTest(numbers=numbers):
                pairs = [(n, str(n)) for n in numbers]
                self.assertEqual(seasons.local_numbers(pairs, 24, 12), [])

    def test_ordinal_and_explicit_seasons(self):
        for name, expected in (
            ("Title.S02E013.1080p", {2}),
            ("[Title] s3_e14", {3}),
            ("Title 2nd.Season [13]", {2}),
            ("1st Season + 2nd Season + 3rd-Season + 4th_SEASON", {1, 2, 3, 4}),
            ("S02E01 / 3rd Season", {2, 3}),
            ("S00E01 XS02E12 2nd Seasonal x265 1080p S1 Reseed", set()),
        ):
            with self.subTest(name=name):
                self.assertEqual(seasons.marked_seasons(name), expected)

    def test_patch_only_the_obsolete_pairs_and_preserve_user_overrides(self):
        selected = {
            "584833": dict(al=187217, mal=1, alias=["alternate"], coverage=[1, 3]),
            "504950": dict(al=161410, mal=2, sn=4),
            "other": dict(al=187217, mal=3),
        }
        expected = deepcopy(selected)
        expected["584833"].update(al=198720, mal=62987)
        expected["504950"].update(al=179706, mal=59369)
        self.assertEqual(seasons.identity_patches(selected), expected)
        self.assertEqual(seasons.identity_patches(selected), expected)
        overrides = {"584833": {"al": 91, "mal": 62}, "504950": {"al": 90}}
        self.assertEqual(seasons.identity_patches(deepcopy(overrides)), overrides)
        self.assertEqual(seasons.identity_patches({}), {})


class JellyfinNumbers(unittest.TestCase):
    def test_overlapping_boundary_needs_evidence_from_the_rest_of_the_season(self):
        settings = SimpleNamespace(
            **{
                k: Path(".")
                for k in "PR DATA DOWNLOADS CONTAINER TV MOV APP STORE".split()
            }
        )
        with patch.dict(sys.modules, {"settings": settings, "shelf_seasons": seasons}):
            match = load_server("shelf_match")
            x = dict(
                id=1,
                tid="2",
                movie=False,
                sn=1,
                first=13,
                end=None,
                season=2,
                sourceSn=2,
                ep=13,
                st="FINISHED",
                names={"show"},
            )
            series = [dict(Id="s", Name="Show", ProviderIds={"Tmdb": "2"})]

            def result(numbers):
                eps = [
                    dict(ParentIndexNumber=2, IndexNumber=n, SeriesId="s")
                    for n in numbers
                ]
                return match.mapped({"1": x}, [], series, eps)[0]["1"]

            local = result(range(1, 14))
            self.assertFalse(local["mixed"])
            self.assertEqual(local["offset"], 0)
            absolute = result(range(13, 26))
            self.assertFalse(absolute["mixed"])
            self.assertEqual(absolute["offset"], 12)
            self.assertTrue(result([13])["mixed"])
            self.assertTrue(result([1, 25])["mixed"])


class CandidateNumbers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        modules = {
            "shelf_jobs": SimpleNamespace(Path=Path, re=re),
            "shelf_seasons": seasons,
            "shelf_quality": load_server("shelf_quality"),
            "link_audit": load_server("link_audit"),
        }
        with patch.dict(sys.modules, modules):
            cls.episodes = load_server("shelf_episodes")

    def pool(self, names, path="Collection/Season 2", **changes):
        x = dict(season=2, sn=2, first=1, ep=24, tm_seasons={1: 12, 2: 24})
        x.update(changes)
        files = [
            dict(
                name=n,
                kind="archive" if n.endswith(".zip") else "video",
                fid=str(i),
                size=10**8,
            )
            for i, n in enumerate(names)
        ]
        probe = dict(
            scan_complete=True, folders=[dict(path=path, fid="root", files=files)]
        )
        before = deepcopy(probe)
        result = self.episodes.candidates(x, probe)
        self.assertEqual(before, probe)
        return result

    def test_cumulative_and_local_keep_distinct_numbers_and_versions(self):
        files = [f"Title S02E{n:02}.mkv" for n in range(13, 37)]
        files += [
            "Title 2nd Season [13][4K].mkv",
            "Title S02E13 1080p.zip",
            "Title S02E36.zip",
        ]
        rows = self.pool(files)
        self.assertEqual(sorted(rows), list(range(1, 25)))
        self.assertEqual([v["number"] for v in rows[1]], [13, 13, 13])
        self.assertEqual(rows[1][0]["details"]["resolution"], "4K")
        self.assertEqual(rows[24][0]["number"], 36)
        local = self.pool(["Title S02E01.mkv", "Title S02E13.mkv", "Title S02E24.mkv"])
        self.assertEqual(sorted(local), [1, 13, 24])
        self.assertEqual(local[13][0]["number"], 13)

    def test_explicit_route_beats_history_and_does_not_infer_a_missing_first_file(self):
        rows = self.pool(
            ["S02E26.mkv", "S02E36.mkv"], first=25, ep=12, tm_seasons={1: 13, 2: 12}
        )
        self.assertEqual(sorted(rows), [2, 12])
        self.assertEqual(rows[2][0]["number"], 26)
        self.assertFalse(self.pool(["S02E14.mkv", "S02E15.mkv"], first=13))
        self.assertFalse(self.pool(["S02E25.mkv"], tm_seasons={1: 12, 2: 25}))
        self.assertFalse(self.pool(["S02E25.mkv"], tm_seasons={2: 24}))
        self.assertFalse(self.pool(["S02E25.mkv"], tm_seasons={1: None, 2: 24}))

    def test_conflicting_ranges_do_not_produce_truncated_offers(self):
        for nums in ((13, 14), (1, 25), (13, 36, 37)):
            with self.subTest(nums=nums):
                self.assertFalse(self.pool([f"S02E{n:02}.mkv" for n in nums]))
        self.assertFalse(self.pool(["S02E01.mkv"], auditOnly=True))

    def test_separate_seasons_and_require_strong_evidence_for_unmarked_files(self):
        names = [
            "Title 1st Season [01].mkv",
            "Title 2nd Season [02].mkv",
            "Title S03E01.mkv",
        ]
        rows = self.pool(names, path="Collection/Versions")
        self.assertEqual(list(rows), [2])
        self.assertEqual(rows[2][0]["name"], names[1])
        self.assertEqual(list(self.pool(["01.mkv"], path="Collection/2nd Season")), [1])
        self.assertFalse(self.pool(["S02E01.mkv"], path="Collection/1st Season"))
        self.assertFalse(self.pool(["1st Season S02E01.mkv"]))
        self.assertFalse(self.pool(["25.mkv", "36.mkv"], path="Collection/Versions"))
        whole = self.pool(
            [f"{n}.mkv" for n in range(13, 37)], path="Collection/Versions"
        )
        self.assertEqual(sorted(whole), list(range(1, 25)))


if __name__ == "__main__":
    unittest.main()

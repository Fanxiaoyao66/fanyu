"""The second pass must not mutate the first pass, invent dates or claim a mixed folder."""

import copy
import json
from pathlib import Path
import re
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "server"), *sys.path]):
    import shelf_release_match as release


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.s = SimpleNamespace(
            CACHE=Path(temp.name),
            read=lambda path: json.loads(path.read_bytes()),
            tmdbkey=lambda: self.fail("external TMDB access"),
        )
        self.m = SimpleNamespace(norm=lambda s: re.sub(r"[\W_]+", "", s.lower()))
        self.selected = {"101": dict(bg=101, al=1, route="tv/42", cn="山海之旅")}
        self.db = {
            102: dict(bg=102, cn="山海之旅 第二季", fmt="tv", route="tv/42/season/2", al=2),
            103: dict(
                bg=103,
                cn="剧场版 山海之旅：北国篇",
                route="movie/71",
                al=3,
                mal=13,
                date="2019-09-01",
            ),
            104: dict(
                bg=104,
                cn="山海之旅 春日假期",
                route="tv/42/season/0/episode/3",
                al=4,
                mal=14,
                date="2020-08-01",
            ),
            105: dict(bg=105, cn="山海之旅 M2", route="movie/72", al=5, mal=15, date="2018-12-01"),
        }
        self.films = {
            q["al"]: dict(
                fmt="MOVIE" if k == 105 else "OVA",
                mal=q["mal"],
                date=q["date"],
                titles=[q["cn"]],
                links={2},
                minutes=24,
            )
            for k, q in self.db.items()
            if k != 102
        }
        self.found = {}
        self.meta = {}

    def run_files(self, names, typ="OVA", path="山海之旅/附录"):
        pending = {("101", 0, "待核对"): [("source", path, typ, [(n, 500_000_000) for n in names])]}
        before = copy.deepcopy((pending, self.selected, self.db, self.films))
        release.attach(
            pending,
            {"source": ("101", set(), {})},
            self.selected,
            self.db,
            self.films,
            {},
            self.found,
            self.meta,
            self.m,
            self.s,
        )
        self.assertEqual((pending, self.selected, self.db, self.films), before)

    def test_season_bridge_ova_with_movie_route_and_special(self):
        self.run_files(
            [
                "[字幕组] 山海之旅 北国篇 OVA 2019 [1080p].mp4",
                "山海之旅 - 春日假期 [S00E03] [BDRip].mkv",
                "山海之旅 预告.mkv",
                "山海之旅 01.mkv",
            ]
        )
        self.assertEqual(set(self.found), {"103", "104"})
        for k, kind in [("103", "MOVIE"), ("104", "OVA")]:
            item = self.found[k]
            self.assertTrue(item["verifiedExtra"])
            self.assertEqual(item["root"], "tv/42")
            self.assertEqual(item["type"], kind)
            self.assertEqual(item["route"], self.meta[k]["route"])
            self.assertEqual(list(item["refs"]["source"]["files"].values()), [1])

    def test_reserve_ids_routes_and_proofs(self):
        self.run_files(["山海之旅 OVA 北国篇.mkv"])
        original = copy.deepcopy((self.found, self.meta))
        self.run_files(["山海之旅 北国篇 OVA [4K].mp4"])
        self.assertEqual((self.found, self.meta), original)
        self.found["99"] = dict(route="tv/42/season/0/episode/3", refs={})
        self.run_files(["山海之旅 春日假期 S00E03.mkv"])
        self.assertNotIn("104", self.found)
        self.found["99"]["route"] = "movie/101"
        fp = release.extras.fp("山海之旅/附录", "山海之旅 春日假期 S00E03.mkv", 500_000_000)
        self.found["99"]["refs"] = {"source": dict(files={fp: 1})}
        self.run_files(["山海之旅 春日假期 S00E03.mkv"])
        self.assertNotIn("104", self.found)

    def test_wrong_numbers_noise_and_ambiguous_aliases(self):
        self.run_files(
            [
                "山海之旅 OVA02 春日假期.mkv",
                "山海之旅 春日假期 S00E02.mkv",
                "山海之旅 S01E02 北国篇.mp4",
                "山海之旅 北国篇 2021.mp4",
                "山海之旅 春日假期 OVA.exe",
                "山海之旅 OVA.mp4",
                "山海之旅 北国篇 OVA PV.mkv",
            ]
        )
        self.run_files(["山海之旅 Movie M25.mkv", "山海之旅 M2 2020.mp4"], "MOVIE")
        self.assertFalse(self.found)
        self.db[106] = dict(self.db[105], bg=106, al=6, mal=16, route="movie/73")
        self.films[6] = dict(self.films[5], mal=16)
        self.run_files(["山海之旅 Movie M2.mkv"], "MOVIE")
        self.assertFalse(self.found)

    def test_missing_relationship_or_platform_conflict(self):
        self.db[102]["route"] = "tv/777/season/2"
        self.run_files(["山海之旅 北国篇 OVA.mkv"])
        self.db[102]["route"] = "tv/42/season/2"
        self.db[103]["mal"] = 404
        self.run_files(["山海之旅 北国篇 OVA.mkv"])
        self.db[103].update(mal=13, date="2025-07-07")
        self.run_files(["山海之旅 北国篇 OVA.mkv"])
        self.assertFalse(self.found)

    def test_cached_special_needs_one_exact_air_date(self):
        self.db[104]["route"] = "tv/42"
        (self.s.CACHE / "tv_42.json").write_text(json.dumps({"seasons": [[0, "", 4]]}))
        cache = self.s.CACHE / "specials_42.json"
        ep = [3, "2020-08-01", "", ""]
        cache.write_text(json.dumps({"episodes": [ep, [4, *ep[1:]]]}))
        self.run_files(["山海之旅 春日假期 OVA.mkv"])
        self.assertFalse(self.found)
        cache.write_text(json.dumps({"episodes": [ep]}))
        self.run_files(["山海之旅 春日假期 OVA.mkv"])
        self.assertEqual(self.found["104"]["route"], "tv/42/season/0/episode/3")

    def test_movie_cache_disagreement_and_duplicate_files(self):
        cache = self.s.CACHE / "movie_71.json"
        for entry in ({"id": 87}, {"release_date": "2024-09-09"}, {"genres": [33]}):
            cache.write_text(json.dumps(entry))
            self.run_files(["山海之旅 北国篇 OVA.mkv"])
            self.assertFalse(self.found)
        cache.write_text(json.dumps({"id": 71, "genres": [16], "release_date": "2019-09-01"}))
        self.run_files(["山海之旅 北国篇 OVA.mkv"] * 2)
        self.assertFalse(self.found)

    def test_bilingual_titles_and_distinct_subtitles(self):
        self.db[103]["jp"] = "Journey in the North"
        self.run_files(
            ["[字幕组] 山海之旅 北国篇 [Journey in the North] OVA.mkv", "春日假期 OVA.mkv"]
        )
        self.assertEqual(set(self.found), {"103", "104"})
        self.found.clear()
        self.meta.clear()
        self.run_files(["春日假期 OVA.mkv"], path="无关作品/OVA")
        self.assertFalse(self.found)


if __name__ == "__main__":
    unittest.main()

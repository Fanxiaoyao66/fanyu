"""Semantic comparisons are advisory and cannot create download targets."""

from pathlib import Path
from copy import deepcopy
import json
import re
import sys
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "server"), *sys.path]):
    import shelf_review as review
    import shelf_review_ai as ai


def normalize(s):
    return re.sub(r"[\W_]+", "", s.lower())


class Unit:
    def __matmul__(self, other):
        return 1.0


def same_vector(texts):
    # Even perfect similarity cannot override an identity/number conflict.
    return {s: Unit() for s in texts}


class AdvisoryTests(unittest.TestCase):
    def setUp(self):
        self.key = ("11", 0, "OVA 待核对")
        self.c = dict(
            aid=42,
            title="山海旅人 特别篇",
            names=["山海旅人 特别篇", "Islands Journey OVA"],
            typ="OVA",
            year=2020,
            episodes=2,
            direct=True,
            own=False,
            route="tv/42/season/0",
            season=0,
            mal=99,
        )
        self.files = ["Islands Journey OAD01.mkv", "Islands Journey OAD02.mkv"]
        self.works = {}
        self.options = {"11": [self.c]}
        self.kind = "OVA"

    def run_group(self, vector=same_vector):
        rows = [("hidden", "private folder", self.kind, [(name, 440000000) for name in self.files])]
        before = deepcopy((self.works, rows, self.options))
        remaining = [self.key]
        details = [review.explain(self.key, rows)]
        stats = ai.assist(
            remaining, details, {self.key: rows}, self.options, normalize, self.works, vector
        )
        self.assertEqual((self.works, rows, self.options), before)
        self.assertEqual(len(remaining), len(details))
        return remaining, details, stats

    def test_multi_part_advice_stays_read_only(self):
        remaining, details, stats = self.run_group()
        self.assertEqual(remaining, [self.key])
        self.assertEqual(stats, dict(aiChecked=1, aiSuggested=1, aiResolved=0))
        self.assertEqual(details[0]["suggestions"][0]["level"], "strong")
        self.assertIn("OAD 01–02", details[0]["detail"])
        details[0]["suggestions"][0]["path"] = "private folder"
        rows, _ = review.public(dict(review=remaining, reviewDetails=details, reviewStats=stats))
        self.assertEqual(rows[0]["id"], 11)
        self.assertNotRegex(json.dumps(rows), r"private|movie/|tv/|\.mkv|hidden|provider|route")

    def test_later_episode_and_year_filter(self):
        self.files = ["Islands Journey OVA04.mkv"]
        self.assertNotIn("suggestions", self.run_group()[1][0])
        self.files = ["Islands Journey OVA 2023.mkv"]
        self.assertNotIn("suggestions", self.run_group()[1][0])
        self.files = ["Islands Journey SP02.mkv", "Islands Journey SP04.mkv"]
        d = self.run_group()[1][0]
        self.assertIn("SP 02、04", d["detail"])
        self.assertEqual(d["category"], "特别篇")

    def test_no_model_preserves_rules(self):
        def offline(words):
            raise ImportError("optional model")

        r, d, s = self.run_group(offline)
        self.assertEqual(r, [self.key])
        self.assertEqual(s["aiChecked"], 0)
        self.assertNotIn("aiNote", d[0])

    def test_ambiguity_is_not_strong(self):
        self.options["11"].append(dict(self.c, aid=43, title="山海旅人 续篇"))
        r, d, s = self.run_group()
        self.assertTrue(all(p["level"] == "possible" for p in d[0]["suggestions"]))
        self.assertEqual(len(d[0]["suggestions"]), 2)

    def test_require_complete_evidence_for_existing_work(self):
        self.c.update(own=True)
        self.works = {"11": dict(al=42, mal=99, date="2020-02-01", route=self.c["route"])}
        self.assertEqual(self.run_group()[2]["aiResolved"], 1)
        for other in (
            "Islands Journey OVA03.mkv",
            "Islands Journey OVA03.exe",
            "Other Movie.mkv",
            "Another OVA.mkv",
        ):
            self.files.append(other)
            self.assertEqual(self.run_group()[2]["aiResolved"], 0)
            self.files.pop()
        self.files.pop()
        self.assertEqual(self.run_group()[2]["aiResolved"], 0)

    def test_special_in_film_directory(self):
        self.kind = "MOVIE"
        self.c.update(typ="MOVIE", route="movie/42", episodes=1)
        self.files = ["Islands Journey Movie [SP].mkv"]
        r, d, s = self.run_group()
        self.assertNotIn("suggestions", d[0])
        self.assertEqual(d[0]["category"], "特别篇")
        self.assertEqual(s["aiResolved"], 0)

    def test_metadata_boundary(self):
        for invalid in ["", "https://example.org", "/media/movies/", "x.mkv", "<div>", None]:
            self.assertFalse(ai.public_title(invalid))
        self.assertEqual(ai.public_title("山海旅人"), "山海旅人")
        captured = {}
        ai.capture(
            captured,
            dict(
                id=42,
                format="OVA",
                status="FINISHED",
                episodes=3,
                startDate=dict(year=2020),
                title=dict(native="山海旅人"),
            ),
        )
        self.assertEqual(captured[42]["episodes"], 3)


if __name__ == "__main__":
    unittest.main()

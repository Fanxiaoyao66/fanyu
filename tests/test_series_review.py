"""Offline checks for group accounting, collision handling and public output."""

from collections import defaultdict
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "server"), *sys.path]):
    import shelf_review as review


def ep(n):
    m = re.search(r"\[(\d+)\]", n)
    return int(m[1]) if m else None


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.m = SimpleNamespace(norm=lambda v: re.sub(r"[\W_]+", "", v.lower()))
        self.size = 510_000_000
        self.pending = defaultdict(list)
        self.parent = {"123": dict(cn="山海之旅", al=31, route="tv/42")}
        self.al = {"31": dict(fmt="TV")}

    def put(self, *names, typ="SPECIAL", path="山海之旅/TV 01-12+SP"):
        return review.note(
            self.pending, "123", 0, "private-code", path, typ, [(n, self.size) for n in names]
        )

    def run_check(self, found=None, partial=False, omit=False):
        keys = set() if omit else set(self.pending)
        with patch.object(review.releases, "attach") as attach:
            clean, inc = review.refine(
                keys,
                self.pending,
                {"private-code": {"partial": partial}},
                {},
                self.parent,
                {},
                {},
                {},
                found or {},
                {},
                self.m,
                None,
                {},
                self.al,
                ep,
            )
            if partial:
                self.assertFalse(attach.call_args.args[0])
        rows, summary = review.finish(
            keys, clean, inc, found or {}, self.parent, {}, self.m, {}, self.al, ep
        )
        return review.public(dict(review=rows, **summary))

    def test_pack_artifacts(self):
        self.put(
            "Show [01].mkv",
            "Show [02].mkv",
            "Show - 03 END.mkv",
            "Show [OP].mp4",
            "ED02.mov",
            "Show [Storyboard].mkv",
        )
        self.assertEqual(self.run_check(), ([], dict(raw=1, filtered=1, matched=0)))

    def test_keep_extra_episode_and_dedicated_folder(self):
        self.put(
            "Show [01].mkv",
            "Show [02].mkv",
            "Show [03].mkv",
            "Show [03.5].mp4",
            "Show [SP01].mp4",
            "Show [Audio Commentary].mp4",
        )
        self.put("Show [01].mkv", "Show [02].mkv", "Show [03].mkv", path="山海之旅/OVAs", typ="OVA")
        rows, stats = self.run_check()
        self.assertEqual(len(rows), stats["raw"])
        self.assertEqual({v["category"] for v in rows}, {"特别篇", "OVA"})
        self.assertEqual(
            {v["detail"].split("，")[0] for v in rows}, {"2 个候选视频", "3 个候选视频"}
        )

    def test_one_match_cannot_close_a_sibling(self):
        path = "山海之旅/剧场版"
        self.put("Movie North.mkv", "Movie South.mkv", typ="MOVIE", path=path)
        proof = {review.extras.fp(path, "Movie North.mkv", self.size): 1}
        found = {"1": dict(refs={"private-code": dict(files=proof)})}
        rows, stats = self.run_check(found, omit=True)
        self.assertEqual(stats["matched"], 0)
        self.assertTrue(rows[0]["detail"].startswith("1 个"))
        proof[review.extras.fp(path, "Movie South.mkv", self.size)] = 1
        self.assertEqual(self.run_check(found, omit=True), ([], dict(raw=1, filtered=0, matched=1)))

    def test_public_fields_and_partial(self):
        self.put("PRIVATE_NAME OAD.exe", typ="OVA")
        rows, stats = self.run_check()
        self.assertEqual(rows[0]["reason"], "仅有压缩包")
        self.assertNotIn("private", json.dumps(rows).lower())
        self.assertEqual(self.run_check(partial=True)[0][0]["reason"], "目录未读完")
        self.assertEqual(review.public({"review": [["", 0, "身份待核对"]]})[0][0]["id"], 0)

    def test_same_movie_versus_sequel(self):
        self.parent["123"].update(route="movie/52", date="2020-01-01")
        self.al["31"]["fmt"] = "MOVIE"
        self.put("山海之旅 [Movie][Ma10p_1080p][x265_flac].mkv", typ="MOVIE")
        self.assertEqual(self.run_check()[1]["matched"], 1)
        self.put("山海之旅 2 [Movie].mkv", typ="MOVIE")
        self.assertEqual(len(self.run_check()[0]), 1)

    def test_preserve_split_ids_and_weekly_placeholders(self):
        split = dict(al=None, route="tv/1/season/2", sn=2)
        selected = {"1": split, "2": {"sn": 2}, "3": {"fmt": "TV"}}
        got = review.hydrate(selected, {1: dict(al=12, route="tv/1"), 2: dict(route="tv/2", al=8)})
        self.assertEqual(got, {"1": split, "2": dict(sn=2, route="tv/2", al=8)})

    def test_confirm_full_season_only(self):
        series = {"4": dict(cn="山海之旅 第二季", al=31, route="tv/42/season/2")}

        def check(num):
            return review.known_season(
                self.parent["123"],
                2,
                [(f"山海之旅 第二季 [{n}].mkv", 42) for n in num],
                series,
                {31: dict(episodes=3)},
                self.al,
                ep,
                self.m.norm,
            )

        self.assertTrue(check([1, 2, 3]))
        self.assertFalse(check([1, 3]))
        series["5"] = dict(route="tv/42/season/2/episode/2")
        self.assertFalse(check([1, 2, 3]))

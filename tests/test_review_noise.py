"""Noisy encodes must not hide real side releases."""

from pathlib import Path
import re
import sys
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "server"), *sys.path]):
    import shelf_review as review


def norm(label):
    return re.sub(r"[\W_]+", "", label.lower())


def ep(name):
    match = re.search(r"\[(\d+)\]", name)
    return int(match[1]) if match else None


def clean(path, labels):
    rows = [("s", path, "SPECIAL", [(n + ".mkv", 500000000) for n in labels])]
    return [n[:-4] for *_, files in review.clean_units(rows, ep) for n, _ in files]


class NoiseTests(unittest.TestCase):
    def test_materials(self):
        keep = [
            "[Mini Gekijou]",
            "[12.5]",
            "[SP01]",
            "OVA02",
            "未放送",
            "剧场版 2",
            "小剧场",
            "外伝",
            "总集篇",
            "SP 01-03",
        ]
        aux = [
            "[TV_Spots]",
            "[MenuOVA]",
            "[Voice Drama 01]",
            "プロモーションビデオ② ネットバージョン",
            "[Special Theme Song]",
            "[Special ED]",
            "[IV02]",
        ]
        self.assertEqual(clean("Show/TV 01-12+SP", keep + aux), keep)

    def test_mixed_and_dedicated_folders(self):
        files = ["Show [01]", "Show [02]", "Show [03]"]
        for path in ["SP 01-03", "剧场版合集", "OVA合集", "OVA合集/BD", "TV+SP/SP 01-03"]:
            self.assertEqual(clean(path, files), files)
        self.assertEqual(clean("TV 01-03+SP", files + ["Show [04]"]), ["Show [04]"])
        self.assertEqual(clean("TV 01-03+SP", files[:2]), files[:2])

    def test_movie_tags_and_numbers(self):
        q = dict(cn="山海的旅途", jp="Hiyokoi", route="movie/10", al=1, date="2020-01-01")

        def known(n, path="影片"):
            return review.already_known(
                q, "MOVIE", n + ".mkv", path, norm, {"1": dict(fmt="MOVIE")}, {}
            )

        for name in (
            "Hiyokoi (DVD 848x480 x264 AAC) Sub(JP+CN)",
            "[山海的旅途][全集][GB][BD-1080P]",
            "[山海的旅途][BDrip][GB_MP4][1920X1080]",
            "[山海的旅途][2160p][BDRip][x265.HDR10.DDP7.1.Atmos]",
        ):
            self.assertTrue(known(name), name)
        for n in ("Hiyokoi 2", "Hiyokoi SP", "Hiyokoi OVA", "Hiyokoi 2018", "Hiyokoi S01E01"):
            self.assertFalse(known(n), n)
        self.assertFalse(known("Movie", "山海的旅途2"))

    def test_absolute_numbering(self):
        one = dict(al=1, cn="BEASTARS", route="tv/9")
        two = dict(al=2, cn="BEASTARS 第二季", route="tv/9/season/2")
        works = {"1": one, "2": two}

        def valid(start=13, title="BEASTARS"):
            files = [(f"[{title}][{n}][1080p][CHS].mkv", 10000) for n in range(start, start + 12)]
            return review.known_season(
                one,
                2,
                files,
                works,
                {1: dict(episodes=12), 2: dict(episodes=12)},
                {"1": dict(fmt="TV"), "2": dict(fmt="TV")},
                ep,
                norm,
            )

        self.assertTrue(valid())
        self.assertFalse(valid(12))
        self.assertFalse(valid(title="BEASTARS OVA"))
        self.assertFalse(valid(title="BEASTARS Another"))
        works["3"] = dict(route="tv/9/season/1/episode/7")
        self.assertFalse(valid())

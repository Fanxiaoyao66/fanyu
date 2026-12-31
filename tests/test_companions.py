"""Offline relationship, season-zero and per-file discovery checks."""

from pathlib import Path
import importlib.util
import json
import re
import tempfile
import unittest
from types import SimpleNamespace

spec = importlib.util.spec_from_file_location(
    "companions", Path(__file__).resolve().parents[1] / "server/shelf_companions.py"
)
extra = importlib.util.module_from_spec(spec)
spec.loader.exec_module(extra)


def normalize(label):
    return re.sub(r"[\W_]+", "", label.lower())


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cache = Path(temp.name)
        self.seasons = self.cache / "tv_45.json"
        self.seasons.write_text(json.dumps({"seasons": [[0, "2018-07-04", 1], [1, "", 13]]}))
        self.m = SimpleNamespace(norm=normalize, short=lambda r: "/".join(r.split("/")[:2]))
        self.s = SimpleNamespace(
            CACHE=self.cache, read=lambda p: json.loads(p.read_bytes()), tmdbkey=lambda: None
        )
        self.tv = dict(cn="示例花园", jp="Example Garden", al=20, route="tv/45")
        self.bg = {
            201: dict(
                bg=201,
                cn="示例花园 外传",
                jp="",
                al=22,
                mal=32,
                date="2019-08-01",
                route="movie/501",
            ),
            202: dict(
                bg=202,
                cn="剧场版 示例花园",
                jp="",
                al=23,
                mal=33,
                date="2020-08-01",
                route="movie/502",
            ),
        }
        self.releases = {}
        for aid, name, year, parent in [
            (21, "Example Garden Special", 2018, 20),
            (22, "Example Garden Gaiden", 2019, 20),
            (23, "Example Garden the Movie", 2020, 22),
        ]:
            extra.capture(
                self.releases,
                dict(
                    id=aid,
                    idMal=aid + 10,
                    title={"native": name},
                    status="FINISHED",
                    duration=24,
                    startDate={"year": year, "month": 7, "day": 4},
                    format="OVA" if aid == 21 else "MOVIE",
                    relations={
                        "edges": [
                            {"relationType": "PREQUEL", "node": {"id": parent, "type": "ANIME"}}
                        ]
                    },
                    episodes=1,
                ),
            )
        self.releases[22]["links"].add(23)

    def run_match(self, rows):
        found, meta, review = {}, {}, set()
        snap = {"share": {"folders": {"示例花园/合集": [[n, 500_000_000] for n in rows]}}}
        extra.attach(
            snap,
            {"share": ("200", None, None)},
            {"200": self.tv},
            self.bg,
            self.releases,
            {20: {21, 22}},
            found,
            meta,
            review,
            self.m,
            self.s,
        )
        return found, meta

    def test_chain_and_multiple_versions(self):
        found, meta = self.run_match(
            [
                "Example Garden 01.mkv",
                "Extra Episode.mkv",
                "第14話 Extra_Episode [CHS].mp4",
                "示例花园 外传 1080p.mkv",
                "Example Garden Gaiden BDRip 4K.mkv",
                "Example Garden the Movie [1080p].mp4",
                "Example Garden the Movie PV 01.mp4",
                "Example Garden the Movie (BD Menu).mkv",
                "示例花园 外传.exe",
                "Example Garden S00E02.mkv",
            ]
        )
        local = str(extra.LOCAL_BASE + 21)
        self.assertEqual(set(found), {local, "201", "202"})
        self.assertEqual(found[local]["route"], "tv/45/season/0/episode/1")
        self.assertTrue(meta[local]["localOnly"])
        seen = set()
        for k, n in [(local, 2), ("201", 2), ("202", 1)]:
            self.assertEqual(found[k]["root"], "tv/45")
            files = found[k]["refs"]["share"]["files"]
            self.assertEqual(len(files), n)
            self.assertTrue(seen.isdisjoint(files))
            seen.update(files)
        records = {local: dict(bangumi_id=int(local), ratings={"bangumi": None})}
        extra.local_ids({local: meta[local]}, records)
        self.assertIsNone(records[local]["bangumi_id"])
        self.assertEqual(records[local]["uid"], "anilist:21")

    def test_unverified_special_stays_out(self):
        for seasons in [[], [[0, "2018-07-04", 2]], [[0, "2018-07-05", 1]]]:
            self.seasons.write_text(json.dumps({"seasons": seasons}))
            self.assertFalse(self.run_match(["Extra Episode.mkv"])[0])

    def test_film_number_must_be_complete(self):
        choices = {1: dict(fmt="MOVIE", names={"examplegardenm2"}, minutes=90, side=False)}

        def match(s):
            return extra.select_file(
                "Example Garden", s, 900_000_000, "MOVIE", "", choices, {"examplegarden"}, normalize
            )

        self.assertIsNone(match("Example Garden M25 [1080p].mkv"))
        self.assertEqual(match("Example Garden M2 [1080p].mkv"), 1)

    def test_missing_or_duplicate_external_identity(self):
        self.bg[202]["mal"] = 99
        self.assertFalse(self.run_match(["Example Garden the Movie.mkv"])[0])
        self.bg[202].update(mal=33, route="movie/501")
        self.assertFalse(self.run_match(["示例花园 外传.mkv", "Example Garden the Movie.mkv"])[0])

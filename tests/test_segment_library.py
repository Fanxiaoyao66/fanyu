"""Offline checks for multiple catalog entries sharing one TMDB season."""

import importlib.util
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


def load_server(name):
    source = Path(__file__).resolve().parents[1] / "server" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, source)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def segment(key, season, first, count):
    route = f"tv/700/season/{season}"
    if first != 1:
        route += f"/episode/{first}"
    return dict(
        id=key,
        tid="700",
        n=f"星海纪事 第{key}篇",
        names=set(),
        fmt="TV",
        st="FINISHED",
        movie=False,
        segment=True,
        ep=count,
        first=first,
        end=None,
        sn=season,
        season=season,
        sourceSn=season,
        ids=[None, None, key, route],
        partStart=first,
        seasonNo=season,
    )


def show(sid, folder):
    return dict(
        Id=sid, Name="星海纪事", ProviderIds={"Tmdb": "700"}, Path="/tv/" + folder
    )


def episode(series, sn, number, played=False, position=0):
    code = f"S{sn:02d}E{number:02d}"
    return dict(
        Id=series["Id"] + "-" + code,
        SeriesId=series["Id"],
        Name=code,
        ParentIndexNumber=sn,
        IndexNumber=number,
        RunTimeTicks=1000,
        UserData=dict(Played=played, PlaybackPositionTicks=position),
        Path=series["Path"] + f"/Season {sn:02d}/{code}.mkv",
    )


class SegmentLibraryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.tv = root / "tv"
        self.tv.mkdir()
        settings = SimpleNamespace(
            DATA=root,
            PR=root,
            APP=root,
            STORE=root,
            TV=self.tv,
            MOV=root / "movies",
            DOWNLOADS=False,
            CONTAINER=False,
            EMBEDDED=True,
            quark_cmd=Mock(side_effect=AssertionError("unexpected worker call")),
        )
        modules = patch.dict(sys.modules, {"settings": settings})
        modules.start()
        self.addCleanup(modules.stop)
        self.match = load_server("shelf_match")
        for name in (
            "shelf_seasons",
            "link_audit",
            "download_guard",
            "shelf_links",
            "shelf_quality",
        ):
            load_server(name)
        self.jobs = load_server("shelf_jobs")
        self.ep = load_server("shelf_episodes")
        self.ep.target = lambda x: ("test", "星海纪事", x["season"])
        self.ep.ensure_allowed = Mock()

    def join(self, works, shows, files):
        index = {str(x["id"]): x for x in works}
        player = {}
        data, _, _ = self.match.mapped(index, [], shows, files, player)
        return data, player

    def test_shared_season_caps_first_middle_and_final_segment(self):
        works = [segment(1, 4, 1, 12), segment(2, 4, 13, 12), segment(3, 4, 25, 13)]
        series = show("one", "星海纪事")
        files = [episode(series, 4, n, played=n <= 12) for n in range(1, 39)]
        data, player = self.join(works, [series], files[::-1])
        for key, first, count in (("1", 1, 12), ("2", 13, 12), ("3", 25, 13)):
            with self.subTest(key=key):
                row = data[key]
                self.assertEqual(
                    (row["planned"], row["total"], row["offset"]),
                    (count, count, first - 1),
                )
                self.assertEqual(
                    [e[:2] for e in row["episodes"]],
                    [[n + 1, first + n] for n in range(count)],
                )
                self.assertEqual(
                    [v["ep"] for v in player[key]["parts"]], list(range(1, count + 1))
                )
                self.assertEqual(row["done"], key == "1")
                self.assertEqual(row["start"], key == "1")

    def test_separate_series_ids_share_provider_but_keep_paths_and_video_ids(self):
        a, b = show("third", "星海纪事 第三篇"), show("fourth", "星海纪事")
        works = [segment(3, 2, 27, 14), segment(4, 2, 41, 10)]
        files = [episode(a, 2, n, played=True) for n in range(27, 41)]
        files += [episode(b, 2, 41, position=370), episode(b, 2, 50), episode(b, 2, 51)]
        for shows in ([a, b], [b, a]):
            with self.subTest(order=shows[0]["Id"]):
                data, player = self.join(works, shows, files)
                self.assertTrue(data["3"]["done"])
                self.assertEqual(
                    (data["3"]["folder"], data["3"]["offset"]), ("星海纪事 第三篇", 26)
                )
                self.assertEqual(
                    (data["4"]["folder"], data["4"]["offset"]), ("星海纪事", 40)
                )
                self.assertEqual(data["4"]["count"], 0)
                self.assertEqual(
                    [e[:4] for e in data["4"]["episodes"]],
                    [[1, 41, 0, 37], [10, 50, 0, 0]],
                )
                self.assertEqual(
                    self.ep.missing(works[1], data["4"]), list(range(2, 10))
                )
                self.assertEqual(player["3"]["parts"][-1]["id"], "third-S02E40")
                self.assertEqual(
                    [(e["id"], e["sn"], e["ep"]) for e in player["4"]["parts"]],
                    [("fourth-S02E41", 2, 1), ("fourth-S02E50", 2, 10)],
                )

    def test_future_episodes_do_not_create_a_first_part_or_progress(self):
        series = show("shared", "星海纪事")
        works = [segment(1, 2, 1, 12), segment(2, 2, 13, 12)]
        files = [
            episode(series, 2, 13, played=True),
            episode(series, 2, 23, position=500),
        ]
        data, player = self.join(works, [series], files)
        self.assertNotIn("1", data)
        self.assertNotIn("1", player)
        self.assertEqual(data["2"]["count"], 1)
        self.assertEqual([e[:2] for e in data["2"]["episodes"]], [[1, 13], [11, 23]])

    def test_merged_jellyfin_series_uses_each_segments_actual_episode_root(self):
        series = show("one", "星海纪事")
        branch = show("one", "星海纪事 第三篇")
        works = [segment(3, 2, 27, 14), segment(4, 2, 41, 10)]
        files = [episode(branch, 2, 27), episode(branch, 2, 40), episode(series, 2, 41)]
        data, _ = self.join(works, [series], files)
        self.assertEqual(data["3"]["folder"], "星海纪事 第三篇")
        self.assertEqual(data["4"]["folder"], "星海纪事")
        self.assertFalse(data["3"]["mixed"] or data["4"]["mixed"])

    def test_multiple_roots_within_one_segment_block_ambiguous_destination(self):
        work = segment(3, 2, 27, 14)
        series = show("one", "星海纪事")
        for sid in ("one", "two"):
            other = show(sid, "星海纪事 第三篇")
            shows = [series] if sid == "one" else [series, other]
            files = [episode(series, 2, 27), episode(other, 2, 28, played=True)]
            with self.subTest(sid=sid):
                data, _ = self.join([work], shows, files)
                self.assertTrue(data["3"]["mixed"])
                with self.assertRaises(ValueError):
                    self.ep.layout(work, data["3"])

    def test_s01_continuation_keeps_physical_season_despite_other_season(self):
        work = dict(segment(2, 1, 13, 12), sourceSn=2)
        series = show("one", "星海纪事")
        files = [
            episode(series, 1, 13),
            episode(series, 1, 24),
            episode(series, 2, 1, played=True),
        ]
        data, player = self.join([work], [series], files)
        self.assertEqual((data["2"]["season"], data["2"]["offset"]), (1, 12))
        self.assertEqual(
            [e["id"] for e in player["2"]["parts"]], ["one-S01E13", "one-S01E24"]
        )
        self.assertFalse(data["2"]["start"])
        self.assertEqual(
            self.ep.layout(work, {})[2:], (1, 12, self.tv / "星海纪事" / "Season 01")
        )

    def test_layout_rejects_conflicting_episode_offset(self):
        for sn, first in ((1, 13), (2, 1), (2, 27), (2, 41)):
            work = segment(2, sn, first, 10)
            with self.subTest(sn=sn, first=first):
                expected = (sn, first - 1, self.tv / "星海纪事" / f"Season {sn:02d}")
                self.assertEqual(self.ep.layout(work, {})[2:], expected)
                self.assertEqual(
                    self.ep.layout(work, dict(season=sn, offset=first - 1))[2:],
                    expected,
                )
                with self.assertRaises(ValueError):
                    self.ep.layout(work, dict(season=sn, offset=0 if first > 1 else 12))
                with self.assertRaises(ValueError):
                    self.ep.layout(work, dict(season=sn + 1, offset=first - 1))

    def test_separate_episode_paths_keep_absolute_numbers_in_their_own_folder(self):
        works = [segment(3, 2, 27, 14), segment(4, 2, 41, 10)]
        shows = [show("third", "星海纪事 第三篇"), show("fourth", "星海纪事")]
        files = [episode(shows[0], 2, 27), episode(shows[1], 2, 41)]
        data, _ = self.join(works, shows, files)
        folders = {3: "星海纪事 第三篇", 4: "星海纪事"}
        self.ep.target = lambda x: ("test", folders[x["id"]], x["season"])
        for work in works:
            path = self.tv / folders[work["id"]] / "Season 02"
            path.mkdir(parents=True)
            (path / f"S02E{work['first'] + 1:02d}.mkv").write_bytes(b"offline")
        for work in works:
            with self.subTest(first=work["first"]):
                row = data[str(work["id"])]
                _, folder, sn, offset, path = self.ep.layout(work, row)
                self.assertEqual(
                    (folder, sn, offset), (folders[work["id"]], 2, work["first"] - 1)
                )
                self.assertEqual(path, self.tv / folder / "Season 02")
                self.assertEqual(
                    self.ep.wanted(work, row, {}, "episode", [1, 2, 3]), [3]
                )

    def test_on_disk_and_missing_use_only_local_episode_numbers(self):
        work = segment(3, 2, 27, 14)
        season = self.tv / "星海纪事" / "Season 02"
        season.mkdir(parents=True)
        for n in (1, 26, 27, 29, 40, 41):
            (season / f"S02E{n:02d}.mkv").write_bytes(b"offline")
        row = dict(
            folder="星海纪事",
            season=2,
            offset=26,
            planned=50,
            episodes=[[2, 28, 0, 0, ""]],
        )
        view = dict(library={"3": row}, blocked={})
        self.ep.enrich({"3": work}, view)
        self.assertEqual(view["blocked"], {})
        self.assertEqual(row["planned"], 14)
        self.assertEqual(row["disk"], [1, 3, 14])
        self.assertEqual(row["missing"], list(range(4, 14)))
        self.assertEqual(self.ep.wanted(work, row, {}, kind="repair"), row["missing"])

    def test_an_isolated_edition_cannot_fill_a_normal_season(self):
        first = dict(
            segment(1, 2, 1, 13),
            tid=None,
            auditOnly=True,
            segment=False,
            auditEpisodes=list(range(1, 14)),
        )
        other = segment(3, 2, 27, 14)
        own = show("isolated", self.jobs.manual_folder(first))
        normal = show("normal", "星海纪事")
        files = [
            episode(own, 2, 1),
            episode(normal, 2, 1, played=True),
            episode(normal, 2, 27),
        ]
        data, player = self.join([first, other], [normal, own], files)
        self.assertFalse(data["1"]["start"])
        self.assertEqual([e["id"] for e in player["1"]["parts"]], ["isolated-S02E01"])
        self.assertEqual([e["id"] for e in player["3"]["parts"]], ["normal-S02E27"])

    def test_nonsegment_local_remap_keeps_legacy_behavior(self):
        work = dict(segment(2, 1, 13, 12), segment=False, season=2, sourceSn=2)
        series = show("one", "星海纪事")
        data, player = self.join(
            [work], [series], [episode(series, 2, 1), episode(series, 2, 12)]
        )
        self.assertEqual((data["2"]["season"], data["2"]["offset"]), (2, 0))
        self.assertEqual([e["ep"] for e in player["2"]["parts"]], [1, 12])
        self.assertEqual(self.ep.layout(work, {})[2:4], (2, 0))


if __name__ == "__main__":
    unittest.main()

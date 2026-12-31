"""Offline release matching tests. All folders, IDs and subtitle payloads are synthetic."""

import importlib.util
from pathlib import Path
import sys
import tempfile
from types import ModuleType
import unittest
from unittest.mock import MagicMock, Mock, patch


spec = importlib.util.spec_from_file_location(
    "matching", Path(__file__).resolve().parents[1] / "server" / "shelf_subtitles.py"
)
matching = importlib.util.module_from_spec(spec)
spec.loader.exec_module(matching)
BASE = "root/[VCB-Studio] 剧场版 紫罗兰永恒花园 10-bit 2160p+1080p HEVC BDRip [MOVIE]"
VIDEO = "[VCB-Studio] Gekijouban Violet Evergarden [Ma10p_2160p_{}][x265_flac].mkv"
AIROTA = "[Airota][Violet Evergarden the Movie][Movie][BDRip Full-HD HEVC-10bit FLAC ASS].CHS.ass"
VCB = "[VCB-Studio] Gekijouban Violet Evergarden [Ma10p_1080p][x265_flac].ass"


def sidecar(name, path, folder="sub", fid="track"):
    return dict(name=name, path=path, folder=folder, fid=fid, size=3000)


def movie(variant="DoVi_P8.1"):
    return dict(
        folderPath=BASE + "/[VCB-Studio] Gekijouban Violet Evergarden [Ma10p_2160p]",
        folder="film",
        name=VIDEO.format(variant),
        season=0,
        number=1,
        link="opaque-share",
    )


def episode():
    return dict(
        folderPath="Animation/Season 02",
        folder="season",
        name="[VCB-Studio] Test Show S02E03 [Ma10p_1080p][x265_flac].mkv",
        season=2,
        number=3,
    )


class MatchTests(unittest.TestCase):
    def test_film_siblings_and_language(self):
        chs = sidecar(AIROTA, BASE + "/外挂字幕 千夏", "chs", "sc")
        backup = sidecar(VCB, BASE + "/外挂字幕 ssnake", "vcb", "other")
        trad = sidecar(AIROTA.replace(".CHS.", ".CHT."), BASE + "/外挂字幕 千夏", "chs", "tc")
        for variant in ("DoVi_P8.1", "SDR"):
            v = movie(variant)
            x = {"movie": True, "verifiedExtra": True}
            d = {"subtitles": [backup, trad, chs]}
            self.assertEqual(matching.choose(x, v, d), (chs, "简中"))
            self.assertEqual(matching.hints(x, v, d), "外挂简中")
            self.assertEqual(matching.choose(x, v, {"subtitles": [backup]}), (backup, ""))
            self.assertEqual(matching.hints(x, v, {"subtitles": [backup]}), "外挂字幕")
            self.assertEqual(matching.hints(x, v, {"subtitles": [trad]}), "外挂繁中")

    def test_film_ambiguity_and_other_titles(self):
        good = sidecar(AIROTA, BASE + "/外挂字幕 千夏")
        x = {"movie": True}
        v = movie()
        alternatives = [
            dict(good, name=AIROTA.replace("the Movie", "Gaiden")),
            dict(good, name=AIROTA.replace("the Movie", "the Movie 2")),
            dict(good, name=AIROTA.replace("[Movie]", "[SP01]")),
            dict(good, name=AIROTA.replace("[Movie]", "[S01E01]")),
            dict(good, name=AIROTA.replace(".CHS.", ".en.")),
            dict(good, path="root/different release/外挂字幕 千夏"),
            dict(good, path=BASE + "/other movie/外挂字幕 千夏"),
            dict(good, path=BASE + "/外挂字幕/S01"),
            dict(good, path=BASE + "/外挂字幕 外传"),
            dict(good, path=BASE + "/外挂字幕/../another"),
            dict(good, name="https://sub.invalid/subtitle.ass"),
            dict(good, name="password=x.ass"),
            dict(good, name="subtitle.zip"),
            dict(good, fid="/bad"),
            dict(good, size=16 * 1024**2),
            dict(good, size=0),
            {},
            None,
        ]
        for row in alternatives:
            with self.subTest(row=row):
                self.assertIsNone(matching.choose(x, v, {"subtitles": [row]}))
        self.assertIsNone(matching.choose(x, v, {"subtitles": [good, dict(good, fid="ambiguous")]}))

    def test_episode_matching_in_release_folder(self):
        v = episode()
        x = {"movie": False}
        same = sidecar(v["name"][:-4] + ".ass", v["folderPath"], "season")
        child = sidecar("[Airota][Test Show][03][1080p].CHS.ass", v["folderPath"] + "/外挂字幕")
        sibling = sidecar("Test Show - 03 [720p].chs.srt", "Animation/字幕/第二季")
        self.assertEqual(matching.choose(x, v, {"subtitles": [child, same]}), (same, ""))
        for row in (
            child,
            sibling,
            dict(child, name="03.chs.srt"),
            dict(child, name="Test Show 第3话.chs.ass"),
        ):
            with self.subTest(name=row["name"]):
                self.assertEqual(matching.choose(x, v, {"subtitles": [row]}), (row, "简中"))
        root = dict(v, folderPath="/")
        row = dict(child, path="Subtitles")
        self.assertEqual(matching.choose(x, root, {"subtitles": [row]}), (row, "简中"))

    def test_wrong_episode_or_season_must_not_match(self):
        v = episode()
        x = {"movie": False}
        child = sidecar("Test Show S02E03.chs.srt", v["folderPath"] + "/Subs")
        for row in (
            dict(child, name="Test Show S02E04.chs.srt"),
            dict(child, name="Test Show S03E03.chs.srt"),
            dict(child, name="Other Show S02E03.chs.srt"),
            dict(child, name="Test Show SP03.chs.srt"),
            dict(child, name="Test Show - 03 [OVA].chs.srt"),
            dict(child, name="Test Show [Movie][03].chs.srt"),
            dict(child, path="Animation/字幕/第一季"),
            dict(child, name="Test Show - 03.chs.ass", path="Animation/字幕"),
            dict(child, path="Animation/Season 02/Subtitles/S03"),
            dict(child, name="03.chs.srt", path="Animation/字幕"),
            dict(child, name="Test Show S02E03.en.srt", path="Animation/字幕/简中"),
            dict(child, name="Test Show - 03.chs.srt", path="Other/Season 02/字幕"),
        ):
            with self.subTest(row=row):
                self.assertIsNone(matching.choose(x, v, {"subtitles": [row]}))
        self.assertIsNone(
            matching.choose(dict(x, verifiedExtra=True), dict(v, season=0), {"subtitles": [child]})
        )

    def test_only_selected_private_track_is_transferred(self):
        track = sidecar(AIROTA, BASE + "/外挂字幕 千夏")
        other = sidecar(VCB, BASE + "/外挂字幕 ssnake", fid="other")
        src = Mock()
        src.inspect_link.return_value = {
            "subtitles": [other, track],
            "passwords": ["private-marker"],
        }
        tr = Mock()
        dst = Path("film.mkv")
        qapi = Mock(
            side_effect=[
                {"track": {"fid": "selected", "size": track["size"]}},
                {
                    "urls": {"selected": "https://media.invalid/resource"},
                    "cookie": "private-marker",
                },
            ]
        )
        add = Mock(return_value=True)
        with patch.dict(sys.modules, {"shelf_source": src, "shelf_transfer": tr}):
            matching.attach({"movie": True}, {1: (dst, movie())}, qapi, add)
        self.assertEqual(
            qapi.call_args_list[0].kwargs["body"],
            dict(
                link="opaque-share",
                purpose="subtitle",
                folder="sub",
                files=[["track", AIROTA, track["size"]]],
            ),
        )
        self.assertEqual(qapi.call_args_list[1].args, ("urls", "selected"))
        self.assertEqual(add.call_args.args[1], dst)
        side = add.call_args.args[0]
        self.assertEqual((side["ext"], side["lang"], side["size"]), ("ass", "简中", track["size"]))
        tr.metric.assert_called_once_with(dict(kind="subtitles", ok=True))
        self.assertEqual(
            matching.hints({"movie": True}, movie(), src.inspect_link.return_value), "外挂简中"
        )

    def test_reject_changed_file_and_unsafe_download_url(self):
        track = sidecar(AIROTA, BASE + "/外挂字幕 千夏")
        src = Mock()
        src.inspect_link.return_value = {"subtitles": [track]}
        tr = Mock()
        add = Mock()
        for size, url in (
            (track["size"] + 1, "https://media.invalid/resource"),
            (track["size"], "http://media.invalid/"),
            (track["size"], "https://user:pass@media.invalid/"),
            (track["size"], "https://media.invalid/\r\ncookie:x"),
        ):
            qapi = Mock(
                side_effect=[
                    {"track": {"fid": "selected", "size": size}},
                    {"urls": {"selected": url}, "cookie": "private-marker"},
                ]
            )
            with patch.dict(sys.modules, {"shelf_source": src, "shelf_transfer": tr}):
                matching.attach({"movie": True}, {1: (Path("film.mkv"), movie())}, qapi, add)
            add.assert_not_called()


class ValidateTests(unittest.TestCase):
    def test_addsub_checks_before_publish(self):
        # Exercise the actual sink while isolating the worker and all network access.
        app = Path(matching.__file__).parent
        loader = importlib.util.spec_from_file_location("sink", app / "shelf_pipeline.py")
        pipeline = importlib.util.module_from_spec(loader)
        source = ModuleType("shelf_source")
        source.Path = Path
        tr = Mock()
        tr.publish.side_effect = lambda src, dst: src.rename(dst)
        deps = {
            "shelf_source": source,
            "shelf_transfer": tr,
            "shelf_titles": Mock(),
            "shelf_subtitles": matching,
            "fcntl": Mock(),
        }
        payload = b"1\r\n00:00:01,000 --> 00:00:03,000\r\nCaption"
        track = dict(
            url="https://media.invalid/subtitle",
            cookie="private-marker",
            ext="srt",
            size=len(payload),
        )
        response = MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        with patch.dict(sys.modules, deps), tempfile.TemporaryDirectory() as home:
            loader.loader.exec_module(pipeline)
            path = Path(home) / "test.mkv"
            target = path.with_suffix(".zh.srt")
            with (
                patch("urllib.request.urlopen", return_value=response) as open_url,
                patch.object(pipeline.shutil, "chown", create=True),
            ):
                for invalid in (payload + b"extra", b"X" * len(payload)):
                    response.read.return_value = invalid
                    self.assertFalse(pipeline.addsub(track, path))
                    self.assertEqual(list(Path(home).iterdir()), [])
                tr.publish.assert_not_called()
                response.read.return_value = payload
                self.assertTrue(pipeline.addsub(track, path))
                request = open_url.call_args.args[0]
                self.assertNotIn("Cookie", request.headers)
                self.assertEqual(request.unredirected_hdrs.get("Cookie"), track["cookie"])
                self.assertEqual(target.read_bytes(), payload)
                self.assertFalse(pipeline.addsub(track, path))
                tr.publish.assert_called_once()

    def test_supported_text(self):
        ass = "[Script Info]\r\n[Events]\r\nDialogue: 0,0:00:01.00,0:00:05.12,Default,,0,0,0,,测试字幕"
        for encoding in ("utf-8", "utf-8-sig", "utf-16", "gb18030"):
            self.assertTrue(matching.valid_text(ass.encode(encoding), "ass"))
        self.assertTrue(
            matching.valid_text(ass.replace("Dialogue: 0", "Dialogue: Marked=0").encode(), "ssa")
        )
        self.assertTrue(
            matching.valid_text(b"1\r\n00:00:04,100 --> 00:00:05,234\r\nCaption\r\n", "srt")
        )
        self.assertTrue(matching.valid_text(b"WEBVTT\n\n00:03.500 --> 00:06.000\nCaption", "vtt"))

    def test_invalid_content(self):
        for payload, ext in (
            (b"<html>blocked</html>", "srt"),
            (b"[Events]\n<script>alert(1)</script>", "ass"),
            (b"PK\x03\x04\x00binary", "ass"),
            (b"no cues", "srt"),
            (b"\x00WEBVTT\n\n00:03.500 --> 00:06.000\nCaption", "vtt"),
            (b"00:00:03.000 --> 00:00:04.000\nCaption", "vtt"),
            (b"[Events]\nDialogue: malformed", "ssa"),
            (b"1\n00:00:03,003 --> 00:00:06,000\n", "srt"),
            (b"", "srt"),
            (b"1\n00:00:00,000 --> 00:00:01,001\nCaption", "exe"),
        ):
            self.assertFalse(matching.valid_text(payload, ext))


if __name__ == "__main__":
    unittest.main()

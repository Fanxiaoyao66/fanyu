"""Regression tests for the movie destination checks, without a live library or worker."""

import importlib.util
import os
import re
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


def load_server(name):
    source = Path(__file__).resolve().parents[1] / "server" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class MovieDestinationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name).resolve()
        self.movies = home / "movies"
        self.movies.mkdir()
        self.folder = self.movies / "示例电影 (2020)"
        self.outside = home / "outside"
        self.outside.mkdir()
        # Import only the two modules under test. Do not load the user's settings or worker.
        blocked = Mock(side_effect=AssertionError("unexpected worker call"))
        modules = {
            "shelf_match": SimpleNamespace(Path=Path, MOV=home / "unmapped", TV=home / "tv", re=re),
            "settings": SimpleNamespace(quark_cmd=blocked, EMBEDDED=True),
            "download_guard": SimpleNamespace(
                canonical_name=blocked,
                ensure_allowed=blocked,
                owned_seasons=blocked,
                requested_season=blocked,
            ),
            "shelf_links": SimpleNamespace(ref=blocked),
            "shelf_transfer": SimpleNamespace(),
            "shelf_titles": SimpleNamespace(),
            "fcntl": SimpleNamespace(),
        }
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(sys.modules, modules))
        self.jobs = load_server("shelf_jobs")
        # shelf_source normally exports the shelf_jobs names through shelf_episodes.
        sys.modules["shelf_jobs"] = sys.modules["shelf_source"] = self.jobs
        self.pipeline = load_server("shelf_pipeline")
        for module in (self.jobs, self.pipeline):
            stack.enter_context(patch.object(module, "MOV", self.movies))

    def check(self, expected, folder=None):
        folder = folder or self.folder
        result = self.jobs.movie_check(folder)
        self.assertIsInstance(result, dict)
        self.assertEqual(result["status"], expected, result)
        self.assertRegex(result["message"], r"[\u4e00-\u9fff]")
        self.assertNotIn(str(self.movies), result["message"])
        self.assertIs(self.pipeline.movie_conflict(folder), expected != "ready")
        name = os.path.relpath(folder, self.movies)
        self.assertEqual(bool(self.jobs.on_disk(name, None)), expected == "video")

    def test_new_and_empty_directories_are_available_without_creating_any_files(self):
        self.check("ready")
        self.assertFalse(self.folder.exists())
        self.folder.mkdir()
        self.check("ready")
        self.assertFalse(list(self.folder.iterdir()))

    def test_lingering_metadata_empty_videos_partial_downloads_and_trash_are_not_movies(self):
        self.folder.mkdir()
        residue = {
            "poster.jpg": b"poster",
            "fanart.png": b"image",
            "movie.nfo": b"metadata",
            "电影.zh-Hans.ass": b"subtitle",
            "电影.srt": b"subtitle",
            "电影.mkv": b"",
            "电影.MP4": b"",
            "电影.mkv.part": b"fragment",
            "电影.mkv.001": b"chunk",
            "电影.mp4.aria2": b"state",
            ".fanyu-demo-0.trash": b"recycled",
        }
        for filename, content in residue.items():
            (self.folder / filename).write_bytes(content)
        hidden = self.folder / ".fanyu-demo.trash"
        hidden.mkdir()
        (hidden / "旧视频.mkv").write_bytes(b"hidden")
        self.check("ready")
        self.assertEqual((hidden / "旧视频.mkv").read_bytes(), b"hidden")
        self.assertEqual({n: (self.folder / n).read_bytes() for n in residue}, residue)
        (self.folder / "电影.mkv").write_bytes(b"restored")
        self.check("video")

    def test_existing_video_extensions_are_case_insensitive_and_zero_size_is_ignored(self):
        self.folder.mkdir()
        for ext in ("mKv", "Mp4", "AvI", "mOv", "m4V", "Ts", "WebM", "M2TS", "MPG", "Mpeg"):
            with self.subTest(extension=ext):
                path = self.folder / ("长片." + ext)
                path.touch()
                self.check("ready")
                path.write_bytes(b"v")
                self.check("video")
                self.assertEqual(path.read_bytes(), b"v")
                path.unlink()

    def test_path_outside_movie_root_never_counts_as_owned(self):
        (self.outside / "unrelated.mkv").write_bytes(b"other movie")
        self.check("unsafe", self.movies / ".." / self.outside.name)
        self.check("unsafe", self.outside)
        self.assertFalse(self.jobs.on_disk(str(self.outside), None))
        self.assertEqual((self.outside / "unrelated.mkv").read_bytes(), b"other movie")

    def test_destination_occupied_by_a_regular_file_is_unsafe(self):
        self.folder.write_bytes(b"keep me")
        self.check("unsafe")
        self.assertEqual(self.folder.read_bytes(), b"keep me")

    def symlink(self, link, target, directory=False):
        try:
            link.symlink_to(target, target_is_directory=directory)
        except OSError as exc:
            if os.name == "nt" and getattr(exc, "winerror", None) == 1314:
                self.skipTest("Creating symlinks requires Windows developer mode")
            raise

    def test_destination_directory_link_is_unsafe_even_if_it_points_inside_root(self):
        actual = self.movies / "another movie"
        actual.mkdir()
        self.symlink(self.folder, actual, directory=True)
        self.check("unsafe")
        self.assertTrue(self.folder.is_symlink())
        self.assertFalse(list(actual.iterdir()))

    def test_symlinked_video_does_not_count_as_owned_or_allow_download(self):
        self.folder.mkdir()
        target = self.outside / "other.mkv"
        target.write_bytes(b"keep")
        self.symlink(self.folder / "film.MKV", target)
        self.check("unsafe")
        self.assertEqual(target.read_bytes(), b"keep")
        target.unlink()
        self.check("unsafe")

    def test_write_permission_required_on_library_or_existing_destination(self):
        # Simulate a read-only mount even when tests run under a privileged container user.
        os_view = SimpleNamespace(**vars(os))
        os_view.access = lambda path, mode, **kwargs: not (mode & os.W_OK)
        with patch.object(self.jobs, "os", os_view):
            self.check("unwritable")
            self.folder.mkdir()
            self.check("unwritable")


if __name__ == "__main__":
    unittest.main()

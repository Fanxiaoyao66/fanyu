"""Offline media-recycle tests. Only scratch paths and a fake Jellyfin client are used."""

import importlib.util
import json
import os
import sys
import tempfile
import threading
import unittest
from contextlib import nullcontext
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from unittest.mock import Mock, patch


class Reject(Exception):
    pass


class ScratchMedia(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.tv = self.home / "tv"
        self.movies = self.home / "movies"
        self.private = self.home / "private"
        self.folder = self.tv / "示例"
        for folder in (self.private, self.movies, self.folder):
            folder.mkdir(parents=True)
        self.video = self.folder / "第01集.mkv"
        self.sub = self.folder / "第01集.zh-Hans.ass"
        self.path = "/jf/tv/示例/" + self.video.name
        # No settings, credentials, real media paths, server bootstrapping or HTTP clients.
        dependencies = {
            "settings": SimpleNamespace(
                MEDIA_MANAGE=True, JF_ROOT="/jf/tv", JF_MOV_ROOT="/jf/film"
            ),
            "shelf_wait": SimpleNamespace(Reject=Reject),
            "shelf_jobs": SimpleNamespace(TV=self.tv, MOV=self.movies),
            "shelf_match": SimpleNamespace(PR=self.private),
        }
        source = Path(__file__).resolve().parents[1] / "server" / "shelf_media.py"
        spec = importlib.util.spec_from_file_location("_scratch_shelf_media", source)
        self.media = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, dependencies):
            spec.loader.exec_module(self.media)
        # Limit injected filesystem errors to this private module, not process-wide os.unlink.
        self.media.os = SimpleNamespace(**vars(os))
        self.media.playing = Mock(return_value=False)
        self.media.notify = Mock(return_value=True)
        self.now = 1_000_000
        self.media.time = SimpleNamespace(monotonic=lambda: self.now, time=lambda: self.now)
        self.parts = [{"id": "item-a", "ep": 1, "sn": 2}]
        self.client = SimpleNamespace(
            play_index={"items": {"31": {"title": "示例", "movie": False, "parts": self.parts}}},
            media_paths={"item-a": self.path},
            token=None,
        )
        self.state = SimpleNamespace(
            jf=self.client,
            info={"library": {"31": {"movie": False}}},
            current={},
            scanlock=threading.Lock(),
            mutex=threading.Lock(),
            pending=threading.Event(),
            previews={"31": "old"},
        )
        self.media.decorate(self.client, self.state.info)
        self.target = {"id": "31", "ep": 1}

    def act(self, action, **fields):
        return self.media.action(self.state, {"action": action, **fields})

    def preview(self):
        return self.act("mediaPreview", **self.target)

    def trash(self, token=None):
        token = token or self.preview()["token"]
        self.act("mediaTrash", token=token, **self.target)
        return self.act("mediaList")["items"][0]["trashId"]

    def purge(self, key, token, word="永久删除"):
        return self.act("mediaPurge", trashId=key, token=token, confirm=word)


class MediaPolicyTests(ScratchMedia):
    def test_mapping_requires_exact_root_type_and_relative_video(self):
        self.assertEqual(
            self.media.resolve(self.path, False), (self.tv, PurePosixPath("示例/第01集.mkv"))
        )
        self.assertEqual(
            self.media.resolve("/jf/film/电影.mp4", True), (self.movies, PurePosixPath("电影.mp4"))
        )
        for bad in (
            "jf/tv/a.mkv",
            "/jf/tv2/a.mkv",
            "/jf/film/a.mkv",
            "/jf/tv/../a.mkv",
            "/jf/tv/.private/a.mkv",
            "/jf/tv/a\\b.mkv",
            "/jf/tv/.a.mkv",
            "/jf/tv/a.mkv\n",
            "/jf/tv/a.srt",
            "/outside/a.mkv",
        ):
            with self.subTest(path=bad):
                self.assertIsNone(self.media.resolve(bad, False))
        self.media.ROOTS += (("/jf/tv/示例", self.movies, False),)
        self.assertIsNone(self.media.resolve(self.path, False))

    def test_decorate_seasons_movies_mixed_and_disabled(self):
        self.client.play_index["items"]["51"] = {
            "title": "电影",
            "movie": True,
            "parts": [{"id": "item-m", "ep": 0, "sn": 0}],
        }
        self.client.media_paths["item-m"] = "/jf/film/电影.mp4"
        view = {"library": {"31": {"seasons": {}}, "51": {"movie": True}}}
        self.media.decorate(self.client, view)
        self.assertTrue(view["library"]["51"]["manageable"])
        self.assertEqual(view["library"]["31"]["manageableSeasons"], {"2": [1]})
        self.assertEqual(set(self.client.media_index), {("31", 2, 1), ("51", 0, 0)})
        self.media.decorate(self.client, {"library": {"31": {"mixed": True}}})
        self.assertFalse(self.client.media_index)
        self.media.MEDIA_MANAGE = False
        self.media.decorate(self.client, view)
        self.assertFalse(self.client.media_index)
        with self.assertRaises(Reject):
            self.act("mediaList")

    def test_multi_episode_file_never_becomes_a_single_episode_action(self):
        for item in ("item-a", "item-b"):
            with self.subTest(item=item):
                self.parts[:] = [self.parts[0], {"id": item, "ep": 2, "sn": 2}]
                self.client.media_paths[item] = self.path
                self.state.info = {"library": {"31": {"movie": False}}}
                self.media.decorate(self.client, self.state.info)
                self.assertNotIn("manageableEpisodes", self.state.info["library"]["31"])
                self.assertFalse(self.client.media_index)
                with self.assertRaises(Reject):
                    self.preview()

    def test_clipped_multi_episode_duplicate_paths_and_ambiguous_slot(self):
        def verify():
            self.state.info = {"library": {"31": {"movie": False}}}
            self.media.decorate(self.client, self.state.info)
            self.assertFalse(self.client.media_index)
            self.assertNotIn("manageableEpisodes", self.state.info["library"]["31"])

        self.client.spanning_items = {"item-a"}
        verify()
        self.client.spanning_items.clear()
        self.client.media_paths["item-b"] = self.path.replace("/示例/", "//示例/")
        verify()
        self.client.media_paths["item-b"] = "/jf/tv/示例/其他版本.mkv"
        self.parts.append({"id": "item-b", "ep": 1, "sn": 2})
        verify()

    def test_invalid_target_busy_and_followed_titles_stop_before_filesystem_access(self):
        self.media.directory = Mock(side_effect=AssertionError("unexpected access"))
        for fields in (
            {"id": "31", "ep": True},
            {"id": "31", "ep": 1, "sn": False},
            {"id": "unknown", "ep": 1, "path": self.path},
            {"id": "31", "ep": 2},
        ):
            with self.assertRaises(Reject):
                self.act("mediaPreview", **fields)
        for job in ({"stage": "running"}, {"parts": {"2": {"stage": "queued"}}}, {"auto": True}):
            self.state.current = {"jobs": {"31": job}}
            with self.assertRaises(Reject):
                self.preview()
        self.state.current = {"waiting": {"31": {"auto": True}}}
        with self.assertRaises(Reject):
            self.preview()
        self.state.current = {}
        self.state.info["following"] = ["31"]
        with self.assertRaises(Reject):
            self.preview()

    def test_tokens_expire_and_cannot_be_replayed_after_a_failed_confirmation(self):
        self.media.directory = lambda *_: nullcontext(object())
        stamp = [14, 123, 1, 5]
        self.media.plan = lambda *_: [{"name": self.video.name, "stamp": list(stamp)}]
        self.media.save = Mock(side_effect=AssertionError("unexpected mutation"))
        token = self.preview()["token"]
        self.now += 181
        with self.assertRaises(Reject):
            self.trash(token)
        token = self.preview()["token"]
        stamp[3] += 1
        with self.assertRaises(Reject):
            self.trash(token)
        stamp[3] -= 1
        with self.assertRaises(Reject):
            self.trash(token)
        token = self.preview()["token"]
        self.media.playing.return_value = True
        with self.assertRaises(Reject):
            self.trash(token)
        self.media.playing.return_value = False
        with self.assertRaises(Reject):
            self.trash(token)
        self.media.save.assert_not_called()
        self.media.notify.assert_not_called()

    def test_purge_and_restore_reject_untrusted_identifiers(self):
        for key in ("../path", "/absolute", "a" * 31, "a" * 33, "A" * 32, 42, None):
            for action in ("mediaPurgePreview", "mediaPurge", "mediaRestore"):
                with self.subTest(key=key, action=action), self.assertRaises(Reject):
                    self.act(action, trashId=key)


@unittest.skipUnless(
    sys.platform.startswith("linux") and os.open in os.supports_dir_fd,
    "Real directory-descriptor operations require Linux",
)
class MediaFilesystemTests(ScratchMedia):
    def setUp(self):
        super().setUp()
        self.video.write_bytes(b"scratch video")
        self.sub.write_bytes(b"subtitle")
        self.other = self.folder / "第010集.zh.srt"
        self.other.write_bytes(b"unrelated")

    def hidden(self, key, index=0):
        return self.folder / f".fanyu-{key}-{index}.trash"

    def test_exact_file_and_subtitle_round_trip(self):
        preview = self.preview()
        self.assertEqual(preview["sidecars"], [self.sub.name])
        self.assertNotIn(self.path, json.dumps(preview, ensure_ascii=False))
        self.assertEqual(self.video.read_bytes(), b"scratch video")
        key = self.trash(preview["token"])
        self.assertTrue(self.state.pending.is_set())
        self.assertNotIn("31", self.state.previews)
        self.assertFalse(self.video.exists())
        self.assertFalse(self.sub.exists())
        self.assertEqual(self.hidden(key).read_bytes(), b"scratch video")
        self.assertEqual(self.hidden(key, 1).read_bytes(), b"subtitle")
        self.assertEqual(self.other.read_bytes(), b"unrelated")
        self.media.notify.assert_called_once_with(self.client, self.path, "Deleted")
        self.assertEqual(self.media.visible([{"Path": self.path}]), [])
        self.act("mediaRestore", trashId=key)
        self.assertEqual(self.video.read_bytes(), b"scratch video")
        self.assertEqual(self.sub.read_bytes(), b"subtitle")
        self.assertEqual(self.media.store(), {})
        self.media.notify.assert_called_with(self.client, self.path, "Created")
        self.media.decorate(self.client, self.state.info)
        with self.assertRaises(Reject):
            self.trash(preview["token"])
        with self.assertRaises(Reject):
            self.act("mediaRestore", trashId=key)

    def test_purge_needs_fresh_confirmation_and_does_not_touch_replacement(self):
        key = self.trash()
        self.video.write_bytes(b"replacement")
        self.assertEqual(self.media.visible([{"Path": self.path}]), [{"Path": self.path}])
        token = self.act("mediaPurgePreview", trashId=key)["token"]
        with self.assertRaises(Reject):
            self.purge(key, token, "删除")
        self.now += 121
        with self.assertRaises(Reject):
            self.purge(key, token)
        self.assertTrue(self.hidden(key).is_file())
        token = self.act("mediaPurgePreview", trashId=key)["token"]
        self.purge(key, token)
        self.assertFalse(self.hidden(key).exists())
        self.assertFalse(self.hidden(key, 1).exists())
        self.assertEqual(self.video.read_bytes(), b"replacement")
        self.assertEqual(self.other.read_bytes(), b"unrelated")
        self.assertEqual(self.act("mediaList")["items"], [])
        with self.assertRaises(Reject):
            self.purge(key, token)

    def test_modified_file_or_subtitle_invalidates_preview(self):
        for file in (self.sub, self.video):
            token = self.preview()["token"]
            file.write_bytes(file.read_bytes() + b" changed")
            with self.assertRaises(Reject):
                self.trash(token)
            self.assertTrue(self.video.is_file() and self.sub.is_file())
            self.assertFalse(self.media.store())
        self.media.notify.assert_not_called()

    def test_no_overwrite_when_restoring_video_or_subtitle(self):
        key = self.trash()
        for conflict in (self.video, self.sub):
            conflict.write_bytes(b"new file")
            with self.assertRaises(Reject):
                self.act("mediaRestore", trashId=key)
            self.assertEqual(conflict.read_bytes(), b"new file")
            self.assertTrue(self.hidden(key).exists() and self.hidden(key, 1).exists())
            self.assertIn(key, self.media.store())
            conflict.unlink()
        self.act("mediaRestore", trashId=key)
        self.assertEqual(self.video.read_bytes(), b"scratch video")

    def test_shared_stem_keeps_subtitles_for_other_encodes(self):
        second = self.video.with_suffix(".mp4")
        second.write_bytes(b"other encode")
        self.assertEqual(self.preview()["sidecars"], [])
        self.trash()
        self.assertEqual(self.sub.read_bytes(), b"subtitle")
        self.assertEqual(second.read_bytes(), b"other encode")

    def test_symlinked_media_sidecar_and_directory_are_not_followed(self):
        sentinel = self.home / "unmanaged.mkv"
        sentinel.write_bytes(b"sentinel")
        for file in (self.video, self.sub):
            original = file.read_bytes()
            file.unlink()
            file.symlink_to(sentinel)
            with self.assertRaises(Reject):
                self.preview()
            file.unlink()
            file.write_bytes(original)
        moved = self.home / "unmanaged"
        self.folder.rename(moved)
        self.folder.symlink_to(moved, target_is_directory=True)
        with self.assertRaises(Reject):
            self.preview()
        self.assertEqual(sentinel.read_bytes(), b"sentinel")
        self.assertTrue((moved / self.video.name).is_file())
        self.assertFalse(self.media.store())

    def test_tampered_recycled_file_blocks_restore_and_purge(self):
        key = self.trash()
        token = self.act("mediaPurgePreview", trashId=key)["token"]
        self.hidden(key).write_bytes(b"unexpected replacement")
        with self.assertRaises(Reject):
            self.purge(key, token)
        with self.assertRaises(Reject):
            self.act("mediaRestore", trashId=key)
        self.assertIn(key, self.media.store())
        self.assertTrue(self.hidden(key, 1).is_file())
        self.assertFalse(self.video.exists())

    def test_sidecar_move_error_rolls_back_video_and_journal(self):
        move = self.media.move

        def fail_one(fd, before, after):
            if before == self.sub.name:
                raise OSError("simulated sidecar failure")
            return move(fd, before, after)

        with patch.object(self.media, "move", side_effect=fail_one), self.assertRaises(Reject):
            self.trash()
        self.assertEqual(self.video.read_bytes(), b"scratch video")
        self.assertEqual(self.sub.read_bytes(), b"subtitle")
        self.assertFalse(self.media.store())
        self.media.notify.assert_not_called()

    def test_partial_purge_can_resume_but_cannot_restore(self):
        key = self.trash()
        token = self.act("mediaPurgePreview", trashId=key)["token"]
        unlink = os.unlink

        def fail_video(name, *args, **kwargs):
            if name == self.hidden(key).name:
                raise OSError("simulated purge failure")
            return unlink(name, *args, **kwargs)

        with (
            patch.object(self.media.os, "unlink", side_effect=fail_video),
            self.assertRaises(Reject),
        ):
            self.purge(key, token)
        self.assertTrue(self.media.store()[key]["purging"])
        self.assertFalse(self.hidden(key, 1).exists())
        self.assertTrue(self.hidden(key).exists())
        with self.assertRaises(Reject):
            self.act("mediaRestore", trashId=key)
        token = self.act("mediaPurgePreview", trashId=key)["token"]
        self.purge(key, token)
        self.assertFalse(self.hidden(key).exists())
        self.assertFalse(self.media.store())


if __name__ == "__main__":
    unittest.main()

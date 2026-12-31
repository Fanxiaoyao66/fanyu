"""Offline cancellation tests with synthetic bytes, private markers and isolated subprocesses."""

import contextlib
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch


def module(name):
    path = Path(__file__).resolve().parents[1] / "server" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    sys.modules[name] = result
    spec.loader.exec_module(result)
    return result


class CancelTransferTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(
            patch.dict(
                sys.modules,
                {
                    "settings": SimpleNamespace(STORE=self.root),
                    "shelf_match": SimpleNamespace(PR=self.root),
                },
            )
        )
        self.stop = module("shelf_cancel")
        self.tr = module("shelf_transfer")
        self.tr.metric = Mock()
        self.tr.shutil = SimpleNamespace(disk_usage=lambda _: SimpleNamespace(free=10**12))
        self.run_id = "ab" * 8
        self.dest = self.root / ".fanyu-test.stage"
        self.resolve = Mock(return_value=("offline", ""))

    def fetch(self):
        self.tr.fetch(self.resolve, self.dest, 100, "offline", "test", run=self.run_id)

    def test_stop_while_receiving_cleans_only_own_partial_files(self):
        for n in (
            "film.mkv",
            "poster.jpg",
            ".fanyu-other.part",
            ".fanyu-other.part.aria2",
            ".fanyu-other.stage",
            ".fanyu-old.trash",
        ):
            (self.root / n).write_bytes(b"keep")
        before = {p.name for p in self.root.iterdir()}

        def receive(url, cookie, ua, part, callback, *args, **kwargs):
            part.write_bytes(b"unfinished")
            Path(str(part) + ".aria2").write_bytes(b"control")
            self.stop.request(self.run_id)
            callback(10, 100, 5, 1)

        self.tr.raw = Mock(side_effect=receive)
        with self.assertRaises(self.stop.Cancelled):
            self.fetch()
        self.tr.raw.assert_called_once()
        self.resolve.assert_called_once()
        self.stop.clear(self.run_id)
        self.assertEqual(before, {p.name for p in self.root.iterdir()})
        self.assertTrue(all(p.read_bytes() == b"keep" for p in self.root.iterdir()))

    def test_cancel_during_verification_does_not_publish_or_retry(self):
        def receive(url, cookie, ua, part, *args, **kwargs):
            part.write_bytes(b"x" * 100)

        def verify(*args, **kwargs):
            self.stop.request(self.run_id)
            return True

        self.tr.raw = Mock(side_effect=receive)
        self.tr.valid = Mock(side_effect=verify)
        self.tr.publish = Mock()
        with self.assertRaises(self.stop.Cancelled):
            self.fetch()
        self.tr.publish.assert_not_called()
        self.tr.raw.assert_called_once()
        self.assertFalse(self.dest.exists())
        self.assertFalse(list(self.root.glob("*.part")))

    def test_cancel_prevents_late_rename_and_cannot_leak_to_retry(self):
        self.stop.request(self.run_id)
        self.stop.request(self.run_id)
        with self.assertRaises(self.stop.Cancelled):
            self.fetch()
        self.resolve.assert_not_called()
        with self.assertRaises(self.stop.Cancelled):
            with self.stop.publishing(self.run_id):
                self.fail("late publish")
        with self.stop.publishing("dc" * 8):
            self.assertFalse(self.stop.requested("dc" * 8))
        with self.assertRaises(ValueError):
            self.stop.request("../invalid")

    def test_only_the_worker_for_this_run_is_stopped(self):
        cmd = [sys.executable, "-I", "-S", "-c", "import time; time.sleep(20)"]
        with subprocess.Popen(cmd) as worker, subprocess.Popen(cmd) as other:
            try:
                with self.assertRaises(self.stop.Cancelled):
                    with self.tr.watching(worker, self.run_id):
                        self.stop.request(self.run_id)
                        worker.wait(timeout=5)
                self.assertIsNotNone(worker.poll())
                self.assertIsNone(other.poll())
            finally:
                for p in (worker, other):
                    if p.poll() is None:
                        p.kill()
                    p.wait()

    @unittest.skipUnless(os.name == "posix", "Linux service locks")
    def test_marker_and_commit_are_serialized(self):
        ready = threading.Event()
        done = threading.Event()

        def cancel():
            ready.set()
            self.stop.request(self.run_id)
            done.set()

        with self.stop.publishing(self.run_id):
            t = threading.Thread(target=cancel, daemon=True)
            t.start()
            self.assertTrue(ready.wait(2))
            self.assertFalse(done.wait(0.1))
        t.join(2)
        self.assertTrue(done.is_set())
        self.assertTrue(self.stop.requested(self.run_id))

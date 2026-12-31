"""Bounded offline samples. No network client, queue, or library is imported."""

import contextlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


class SpeedSampleTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.base = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.keep = self.base / "other-task.part"
        self.keep.write_bytes(b"keep")
        self.worker = SimpleNamespace(UA_DL="offline-test-agent")
        self.tr = SimpleNamespace(BASE=self.base, raw=Mock())
        self.pipe = SimpleNamespace(pick_files=Mock(), account_url=Mock())
        src = Path(__file__).resolve().parents[1] / "server" / "shelf_speed.py"
        spec = importlib.util.spec_from_file_location("speed", src)
        self.speed = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"shelf_transfer": self.tr, "shelf_pipeline": self.pipe}):
            spec.loader.exec_module(self.speed)
        self.space = Mock(return_value=SimpleNamespace(free=2**40))
        self.speed.shutil = SimpleNamespace(disk_usage=self.space)
        self.v = {
            "name": "private-title.mkv",
            "size": 1024**3,
            "kind": "video",
            "folder": "private-folder",
            "link": "private-share",
            "fid": "private-id",
        }
        self.pick_size(self.v["size"])
        self.pipe.account_url.return_value = ("https://private.invalid/file", "private-cookie")
        self.cleanup = Mock()

    def pick_size(self, size):
        self.pipe.pick_files.return_value = {"private-id": {"fid": "private-saved", "size": size}}

    def tearDown(self):
        self.assertEqual(list(self.base.iterdir()), [self.keep])
        self.assertEqual(self.keep.read_bytes(), b"keep")

    def run_sample(self):
        before = self.v.copy()
        result = self.speed.sample(self.worker, self.v)
        self.assertEqual(before, self.v)
        self.assertNotIn("private", json.dumps(result))
        if result["status"] == "error":
            self.assertEqual(set(result), {"status", "message"})
            self.assertRegex(result["message"], r"[\u4e00-\u9fff]")
        return result

    def fake_raw(self, points):
        def raw(url, cookie, ua, dst, tick, expect, slots, attempt):
            self.assertEqual((url, cookie), self.pipe.account_url.return_value)
            self.assertEqual(
                (ua, expect, slots, attempt), (self.worker.UA_DL, self.v["size"], 16, 0)
            )
            self.assertEqual(dst.parent.parent, self.base)
            self.assertNotIn("private", dst.name)
            dst.write_bytes(b"sample")
            Path(str(dst) + ".aria2").write_bytes(b"worker state")
            try:
                for done, rate, connections in points:
                    tick(done, expect, rate, connections)
                self.fail("The sample ran beyond the last allowed poll")
            finally:
                self.cleanup()

        self.tr.raw.side_effect = raw

    def test_byte_stop_and_exact_pick(self):
        mib = self.speed.MIB
        self.speed.monotonic = Mock(side_effect=[100, 100.5, 103, 104])
        self.fake_raw([(0, 0, 0), (150 * mib, 63 * mib, 16), (197 * mib, 50 * mib, 14)])
        result = self.run_sample()
        self.assertEqual(
            result,
            {
                "status": "done",
                "bytes": 197 * mib,
                "rate": 197 * mib // 4,
                "peak": 63 * mib,
                "seconds": 4.0,
                "connections": 16,
            },
        )
        self.pipe.pick_files.assert_called_once_with([self.v])
        self.pipe.account_url.assert_called_once_with("private-saved")
        self.tr.raw.assert_called_once()
        self.cleanup.assert_called_once()

    def test_timeout_keeps_observed_average(self):
        self.speed.monotonic = Mock(side_effect=[0, 3, 10.25])
        self.fake_raw([(1_000_000, 500_000, 4), (2_000_000, 0, 0)])
        r = self.run_sample()
        self.assertEqual(
            (r["bytes"], r["rate"], r["seconds"]), (2_000_000, int(2_000_000 / 10.25), 10.25)
        )
        self.cleanup.assert_called_once()

    def test_archive_uses_smaller_budget_without_extraction(self):
        self.v.update(kind="archive", name="private.exe", size=150 * self.speed.MIB)
        self.pick_size(self.v["size"])
        self.speed.monotonic = Mock(side_effect=[10, 12])
        self.fake_raw([(50 * self.speed.MIB, 26 * self.speed.MIB, 8)])
        self.assertEqual(self.run_sample()["bytes"], 50 * self.speed.MIB)
        self.cleanup.assert_called_once()

    def test_small_or_invalid_candidate_never_transfers(self):
        for size in (None, -1, True, 95 * self.speed.MIB):
            self.v["size"] = size
            self.assertEqual(self.run_sample()["status"], "error")
        self.pipe.pick_files.assert_not_called()
        self.tr.raw.assert_not_called()

    def test_little_space_before_or_during_sample(self):
        self.space.return_value.free = self.speed.MIB
        self.assertIn("空间", self.run_sample()["message"])
        self.pipe.pick_files.assert_not_called()
        self.space.side_effect = [
            SimpleNamespace(free=2**40),
            SimpleNamespace(free=2**40),
            SimpleNamespace(free=self.speed.MIB),
        ]
        self.fake_raw([(1000, 1000, 1)])
        self.assertIn("空间", self.run_sample()["message"])
        self.cleanup.assert_called_once()

    def test_stale_or_invalid_saved_file(self):
        self.pick_size(self.v["size"] + 1)
        self.assertIn("变化", self.run_sample()["message"])
        self.pipe.account_url.assert_not_called()
        self.pick_size(self.v["size"])
        self.pipe.account_url.return_value = (
            "https://private:pass@private.invalid/data",
            "private",
        )
        self.assertEqual(self.run_sample()["status"], "error")
        self.tr.raw.assert_not_called()

    def test_no_data_and_worker_failure_are_private(self):
        self.speed.monotonic = Mock(side_effect=[0, 10.05])
        self.fake_raw([(0, 0, 0)])
        self.assertEqual(self.run_sample()["status"], "error")
        self.cleanup.assert_called_once()
        self.speed.monotonic = Mock(return_value=0)
        for exc in (
            RuntimeError("private share"),
            subprocess.TimeoutExpired("private command", 55),
        ):

            def fail(url, cookie, ua, dst, *args, failure=exc):
                dst.write_bytes(b"partial")
                raise failure

            self.tr.raw.side_effect = fail
            self.assertEqual(self.run_sample()["status"], "error")
        self.assertEqual(self.tr.raw.call_count, 3)
        self.pipe.pick_files.side_effect = ValueError("private-link")
        self.assertEqual(self.run_sample()["status"], "error")
        self.assertEqual(self.tr.raw.call_count, 3)

    def test_simultaneous_workers_never_share_staging_paths(self):
        ready = threading.Barrier(2)
        self.speed.monotonic = Mock(side_effect=[0, 0, 2, 2])

        def raw(url, cookie, ua, dst, tick, expect, slots, attempt):
            with dst.open("xb") as output:
                output.write(b"sample")
            ready.wait(timeout=3)
            tick(self.speed.MAX_SAMPLE, expect, 1, 16)

        self.tr.raw.side_effect = raw
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = [executor.submit(self.run_sample) for _ in range(2)]
            self.assertEqual([f.result()["status"] for f in results], ["done", "done"])
        self.assertEqual(len({c.args[3].parent for c in self.tr.raw.call_args_list}), 2)

    def test_exit_removes_only_sample_files(self):
        def interrupted(url, cookie, ua, dst, *args):
            dst.write_bytes(b"unfinished")
            Path(str(dst) + ".aria2").write_bytes(b"state")
            raise SystemExit(1)

        self.tr.raw.side_effect = interrupted
        with self.assertRaises(SystemExit):
            self.run_sample()


if __name__ == "__main__":
    unittest.main()

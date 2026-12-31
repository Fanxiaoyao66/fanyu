"""Offline speed-test actions and user-approved switching, with no transfer process."""

import importlib.util
import io
import json
import sys
import threading
import unittest
from contextlib import ExitStack, nullcontext, redirect_stdout
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


class Reject(Exception):
    pass


class Cancelled(Exception):
    pass


FIRST = "a" * 32
SECOND = "b" * 32
OTHER = "c" * 32
RUN = "d" * 16
RESULT = {
    "status": "done",
    "rate": 6_000_000,
    "peak": 8_000_000,
    "bytes": 30_000_000,
    "seconds": 5.0,
    "connections": 4,
}


def output(data, code=0):
    return SimpleNamespace(
        returncode=code, stdout="diagnostic\nSHELF_SPEED=" + json.dumps(data) + "\n"
    )


class ProbeActionTests(unittest.TestCase):
    def setUp(self):
        self.stops = SimpleNamespace(
            Cancelled=Cancelled,
            publishing=Mock(side_effect=lambda run: nullcontext()),
            queue_switch=Mock(),
        )
        self.pool = Mock()
        self.sample = Mock(return_value=RESULT)
        stubs = {
            "shelf_wait": SimpleNamespace(Reject=Reject),
            "shelf_cancel": self.stops,
            "shelf_source": SimpleNamespace(pool_for=self.pool),
            "shelf_speed": SimpleNamespace(sample=self.sample),
        }
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(sys.modules, stubs))
        source = Path(__file__).resolve().parents[1] / "server" / "shelf_probe.py"
        spec = importlib.util.spec_from_file_location("_offline_probe", source)
        self.probe = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.probe)
        self.now = 1200
        self.probe.time = SimpleNamespace(time=lambda: self.now, monotonic=lambda: self.now)
        self.run = Mock(return_value=output({**RESULT, "internal": "private"}))
        self.probe.subprocess = SimpleNamespace(run=self.run, PIPE=-1, DEVNULL=-3)
        self.pending = []

        def schedule(target, **kwargs):
            return SimpleNamespace(start=lambda: self.pending.append(target))

        self.probe.threading = SimpleNamespace(Thread=schedule)
        self.rows = [{"versionId": v, "size": 96 * 1024**2} for v in (FIRST, SECOND, OTHER)]
        self.pref = {"quality": "1080", "group": "示例组"}
        self.state = SimpleNamespace(
            mutex=threading.RLock(),
            current={"jobs": {}},
            info={"time": 1, "blocked": {}},
            idx={"11": {"movie": False}, "12": {"movie": False}},
            previews={"11": self.pref, "12": self.pref},
            error="",
            prefs=Mock(return_value=self.pref),
            cmd=Mock(return_value=["offline-probe"]),
            versions=Mock(return_value=self.rows),
            enqueue=Mock(),
            part_progress=Mock(),
        )

    def act(self, action, version=FIRST, **options):
        request = {"action": action, "id": "11", "ep": 2, "versionId": version, **options}
        with self.state.mutex:
            return self.probe.action(self.state, request)

    def finish(self):
        self.assertEqual(len(self.pending), 1)
        self.pending.pop()()

    def test_selection_rejects_invalid_stale_duplicate_blocked_or_small_versions(self):
        for version in (None, True, 4, "", FIRST[:-1], FIRST.upper(), "f" * 32):
            with self.subTest(version=version), self.assertRaises(Reject):
                self.act("speedTest", version)
        self.rows.append(self.rows[0].copy())
        with self.assertRaises(Reject):
            self.act("speedTest")
        self.rows.pop()
        self.state.info["blocked"]["11"] = "unavailable"
        with self.assertRaises(Reject):
            self.act("speedTest")
        self.state.info["blocked"].clear()
        self.rows[0]["size"] -= 1
        with self.assertRaises(Reject):
            self.act("speedTest")
        self.state.error = "unavailable"
        with self.assertRaises(Reject):
            self.act("speedTest", SECOND)
        self.state.versions.side_effect = Reject("expired")
        with self.assertRaises(Reject):
            self.act("speedStatus", SECOND)
        self.state.cmd.assert_not_called()
        self.assertFalse(self.pending)
        self.run.assert_not_called()

    def test_probe_uses_only_trusted_preferences_and_never_changes_queue_or_ranking(self):
        prev = deepcopy(self.rows)
        before = deepcopy(self.state.current)
        self.assertEqual(self.act("versions")["speeds"], {})
        self.assertEqual(self.act("speedStatus")["status"], "error")
        running = self.act("speedTest", SECOND, quality="4k", group="untrusted", path="private")
        self.assertEqual(running["status"], "running")
        self.run.assert_not_called()
        self.state.cmd.assert_called_once()
        key, work, params = self.state.cmd.call_args.args
        self.assertEqual(key, "11")
        self.assertIs(work, self.state.idx["11"])
        self.assertRegex(params["run"], r"^[a-f0-9]{16}$")
        self.assertEqual(
            params,
            {"mode": "speed", "ep": 2, "versionId": SECOND, "run": params["run"], **self.pref},
        )
        self.finish()
        self.run.assert_called_once()
        self.assertEqual(self.run.call_args.args[0], ["offline-probe"])
        self.assertGreater(self.run.call_args.kwargs["timeout"], 0)
        result = self.act("speedStatus", SECOND)
        self.assertEqual(result, {**RESULT, "stamp": self.now})
        self.assertEqual(self.act("versions"), {"items": prev, "speeds": {SECOND: result}})
        self.assertEqual(self.state.current, before)
        self.state.enqueue.assert_not_called()
        self.stops.queue_switch.assert_not_called()

    def test_worker_runs_off_thread_and_status_stays_responsive(self):
        started, release = threading.Event(), threading.Event()
        workers = []

        def spawn(**options):
            worker = threading.Thread(**options)
            workers.append(worker)
            return worker

        def blocking_run(*args, **kwargs):
            started.set()
            release.wait(3)
            return output(RESULT)

        self.probe.threading = SimpleNamespace(Thread=spawn)
        self.run.side_effect = blocking_run
        try:
            self.assertEqual(self.act("speedTest")["status"], "running")
            self.assertTrue(started.wait(2))
            self.assertTrue(workers[0].is_alive())
            self.assertEqual(self.act("speedStatus")["status"], "running")
        finally:
            release.set()
            for worker in workers:
                worker.join(timeout=3)
        self.assertEqual(self.act("speedStatus")["status"], "done")

    def test_busy_rejection_preserves_original_worker_and_cached_result(self):
        initial = self.act("speedTest")
        self.now += 5
        self.assertEqual(self.act("speedTest"), initial)
        with self.assertRaises(Reject):
            self.act("speedTest", SECOND)
        with self.assertRaises(Reject):
            self.act("speedTest", FIRST, id="12")
        self.assertEqual(self.act("speedStatus"), initial)
        self.finish()
        done = self.act("speedStatus")
        self.assertEqual(done["status"], "done")
        self.assertEqual(self.act("speedTest"), done)
        self.assertEqual(self.act("speedStatus", ep=3)["status"], "error")
        self.assertEqual(self.act("speedStatus", id="12")["status"], "error")
        self.assertEqual(self.act("speedTest", SECOND)["status"], "running")
        self.finish()
        self.assertEqual(self.run.call_count, 2)

    def test_completed_probe_cache_expires_without_triggering_background_work(self):
        self.act("speedTest")
        self.finish()
        self.now += 3
        with self.assertRaises(Reject):
            self.act("speedTest", SECOND)
        self.now += 1
        self.act("speedTest", SECOND)
        self.finish()
        self.now += 595
        self.assertEqual(self.act("speedTest")["status"], "done")
        self.now += 1
        self.assertEqual(self.act("speedStatus")["status"], "error")
        self.assertEqual(set(self.act("versions")["speeds"]), {SECOND})
        self.assertEqual(self.run.call_count, 2)
        self.assertFalse(self.pending)
        self.assertEqual(self.act("speedTest")["status"], "running")
        self.finish()
        self.assertEqual(self.run.call_count, 3)

    def test_errors_are_short_lived_and_malformed_worker_output_is_not_forwarded(self):
        for reply in (
            SimpleNamespace(stdout="private", returncode=1),
            output(RESULT, code=1),
            output({**RESULT, "rate": -1}),
            output({**RESULT, "peak": True}),
            output({**RESULT, "seconds": float("nan")}),
            output({"status": "done"}),
            TimeoutError("private"),
        ):
            with self.subTest(reply=reply):
                self.run.side_effect = [reply]
                self.assertEqual(self.act("speedTest")["status"], "running")
                self.finish()
                error = self.act("speedStatus")
                self.assertEqual(error["status"], "error")
                self.assertNotIn("private", json.dumps(error))
                self.now += 11
                self.assertEqual(self.act("speedTest"), error)
                self.now += 1
                self.assertEqual(self.act("versions")["speeds"], {})
        self.run.side_effect = [output({"status": "error", "message": "测速失败"})]
        self.act("speedTest")
        self.finish()
        self.assertEqual(self.act("speedStatus")["message"], "测速失败")
        self.state.enqueue.assert_not_called()

    def live(self, group=True):
        part = {"run": RUN, "stage": "running", "ep": 2}
        job = {"run": "f" * 16, "stage": "running", "parts": {"2": part}} if group else part
        self.state.current["jobs"]["11"] = job
        row = {"versionId": FIRST, "canSwitch": True, "choices": [FIRST, SECOND]}
        self.state.part_progress.return_value = {"liveVersions": {"2": row}}
        return part, row

    def switch(self, version=SECOND, **options):
        return self.act(
            "switchVersion", version, **{"fromVersion": FIRST, "cancelId": RUN, **options}
        )

    def test_switch_uses_selected_active_member_and_never_submits_another_job(self):
        for group in (True, False):
            with self.subTest(group=group):
                part, _ = self.live(group)
                self.stops.queue_switch.reset_mock()
                before = deepcopy(self.state.current)
                self.assertEqual(self.switch(), {"ok": True})
                self.state.part_progress.assert_called_with("11", part, private=True)
                self.stops.publishing.assert_called_with(RUN)
                self.stops.queue_switch.assert_called_once_with(RUN, 2, FIRST, SECOND)
                self.assertEqual(self.state.current, before)
        self.assertFalse(self.pending)
        self.run.assert_not_called()
        self.state.enqueue.assert_not_called()

    def test_switch_rejects_stale_or_unrelated_choices_and_inactive_members(self):
        with self.assertRaises(Reject):
            self.switch()
        part, live = self.live()
        for fields in (
            {"ep": 3},
            {"cancelId": "f" * 16},
            {"cancelId": None},
            {"fromVersion": OTHER},
            {"version": FIRST},
            {"version": OTHER},
            {"version": "e" * 32},
        ):
            with self.subTest(fields=fields), self.assertRaises(Reject):
                self.switch(**fields)
        for stage in ("queued", "checking", "stored", "library", "cancelled", "failed"):
            part["stage"] = stage
            with self.subTest(stage=stage), self.assertRaises(Reject):
                self.switch()
        part.update(stage="running", cancelling=True)
        with self.assertRaises(Reject):
            self.switch()
        part["cancelling"] = False
        live["canSwitch"] = False
        with self.assertRaises(Reject):
            self.switch()
        live["canSwitch"] = True
        self.rows.pop(1)
        with self.assertRaises(Reject):
            self.switch()
        self.stops.queue_switch.assert_not_called()

    def test_cancellation_publication_lock_and_pending_switch_block_duplicate_changes(self):
        self.live()
        self.stops.publishing.side_effect = Cancelled()
        with self.assertRaises(Reject):
            self.switch()
        self.stops.queue_switch.assert_not_called()
        self.stops.publishing.side_effect = lambda run: nullcontext()
        for exc in (FileExistsError(), OSError()):
            self.stops.queue_switch.side_effect = exc
            with self.assertRaises(Reject):
                self.switch()

    def test_worker_reselects_one_exact_file_from_the_authoritative_pool(self):
        selected = {"versionId": SECOND, "private": "file-b"}
        alternate = {"versionId": FIRST, "private": "file-a"}
        ctl = object()
        work = {"movie": False}

        def execute():
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(self.probe.execute(ctl, work, self.pref, None, 2, SECOND), "speed")
            self.assertTrue(buf.getvalue().startswith("SHELF_SPEED="))
            return json.loads(buf.getvalue().split("=", 1)[1])

        self.pool.return_value = ({2: [alternate, selected], 3: [selected]}, {})
        self.assertEqual(execute(), RESULT)
        self.sample.assert_called_once_with(ctl, selected)
        self.sample.reset_mock()
        for stale in ({3: [selected]}, {2: [selected, selected]}, {2: [alternate]}):
            self.pool.return_value = (stale, {})
            self.assertEqual(execute()["status"], "error")
        self.assertEqual(
            self.probe.execute(ctl, {"movie": True}, self.pref, None, 2, SECOND), "denied"
        )
        self.sample.assert_not_called()


if __name__ == "__main__":
    unittest.main()

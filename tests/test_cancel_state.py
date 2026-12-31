"""Offline queue and cancellation tests. The worker never starts a transfer or contacts Jellyfin."""

import importlib.util
import json
import re
import sys
import tempfile
import unittest
from contextlib import ExitStack
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


def load_server(name):
    source = Path(__file__).resolve().parents[1] / "server" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, source)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class CancelStateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name).resolve()
        self.private = home / "private"
        self.base = home / "progress"
        for folder in (self.private, self.base):
            folder.mkdir()
        (self.private / "access.key").write_text("offline" * 6, encoding="ascii")
        blocked = Mock(side_effect=AssertionError("unexpected external service access"))

        def read(path):
            if home not in path.resolve().parents:
                raise AssertionError("non-fixture path")
            return json.loads(path.read_bytes())

        def catalog():
            return {
                key: {
                    "id": int(key),
                    "n": "示例" + key,
                    "movie": False,
                    "ep": 12,
                    "st": "RELEASING",
                }
                for key in ("101", "102")
            }

        def layout(work, _):
            return "offline-" + work["n"], work["n"], 1, 0, home / "tv" / work["n"]

        settings = SimpleNamespace(PR=self.private, JELLYFIN=False, MEDIA_MANAGE=False)
        episodes = SimpleNamespace(
            PR=self.private,
            TV=home / "tv",
            MOV=home / "movies",
            DOWNLOADS=True,
            Path=Path,
            re=re,
            read=read,
            catalog=catalog,
            layout=layout,
            disk=lambda *_: {},
        )
        stubs = {
            "settings": settings,
            "shelf_match": episodes,
            "shelf_episodes": episodes,
            "shelf_transfer": SimpleNamespace(BASE=self.base),
            "shelf_jf": SimpleNamespace(Client=lambda: SimpleNamespace(scan=blocked)),
            "shelf_index": SimpleNamespace(status=dict),
            "shelf_links": SimpleNamespace(canonical=blocked, ident=blocked, ref=blocked),
            "shelf_activity": SimpleNamespace(Activity=Mock()),
        }
        if sys.platform == "win32":
            stubs["fcntl"] = Mock()
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(sys.modules, stubs))
        self.cancel = load_server("shelf_cancel")
        stack.enter_context(patch.object(self.cancel, "PR", self.private))
        load_server("shelf_wait")
        self.sync = load_server("shelf_sync")
        self.sync.subprocess = SimpleNamespace(run=blocked)
        self.state = self.sync.State(self.private)
        self.state.info["time"] = self.sync.ts()
        self.state.scan = self.state.preview = self.state.do = blocked
        self.jobs = self.state.current["jobs"]

    def action(self, action="status", key="101", **fields):
        code, result = self.state.action(
            {"key": self.state.key, "action": action, "id": key, **fields}
        )
        self.assertEqual(code, 200)
        return result["jobs"].get(key)

    def episode(self, n, key="101"):
        self.action("episode", key, ep=n)
        return self.jobs[key]["parts"][str(n)]

    @staticmethod
    def units(public):
        return {item["ep"]: item for item in public["progress"]["items"]}

    def running(self, part, key="101"):
        part.update(stage="running", dispatch=self.sync.ts())
        self.state.summarize(self.jobs[key])

    def work_once(self, transfer):
        # Exercise the real synchronizer's state transitions, without starting a thread.
        self.state.do = Mock(side_effect=transfer)
        task = self.state.next_job()
        self.assertIsNotNone(task)
        once = patch.object(self.state, "next_job", side_effect=[task, StopIteration()])
        with once, self.assertRaises(StopIteration):
            self.state.work()
        self.state.do.assert_called_once()

    def test_queue_cancel_and_stale_retry_id(self):
        queued = self.action("download", auto=True)
        self.assertEqual(queued["stage"], "queued")
        self.assertEqual(queued["cancelId"], self.jobs["101"]["run"])
        self.assertTrue(queued["auto"])
        done = self.action("cancel", cancelId=queued["cancelId"])
        self.assertEqual(done["stage"], "cancelled")
        self.assertFalse(done["auto"])
        self.assertFalse(done.get("cancelId"))
        self.assertIsNone(self.state.next_job())
        saved = json.loads(self.state.file.read_bytes())
        self.assertEqual(saved["jobs"]["101"]["stage"], "cancelled")
        new = self.action("download")
        self.assertNotEqual(new["cancelId"], queued["cancelId"])
        with self.assertRaises(self.sync.Reject):
            self.action("cancel", cancelId=queued["cancelId"])
        self.assertEqual(self.action()["stage"], "queued")
        self.assertFalse(self.cancel.requested(new["cancelId"]))

    def test_legacy_client_can_withdraw_one_queue_entry_only(self):
        self.action("download")
        self.assertEqual(self.action("cancel")["stage"], "cancelled")
        one = self.episode(1)
        two = self.episode(2)
        with self.assertRaises(self.sync.Reject):
            self.action("cancel")
        self.running(one)
        with self.assertRaises(self.sync.Reject):
            self.action("cancel", ep=1)
        self.assertFalse(self.cancel.requested(one["run"]))
        self.action("cancel", ep=2)
        self.assertEqual(two["stage"], "cancelled")
        self.assertEqual(one["stage"], "running")
        self.action("download", "102")
        other = self.jobs["102"]
        self.running(other, "102")
        with self.assertRaises(self.sync.Reject):
            self.action("cancel", "102")
        self.assertFalse(self.cancel.requested(other["run"]))

    def test_running_job_remains_active_until_worker_acknowledges(self):
        self.state.arm("101", [1, 2], {}, {}, auto=True)
        queued = self.action("download", auto=True)
        run = queued["cancelId"]
        observed = {}

        def transfer(key, job):
            observed["running"] = self.action()
            observed["cancelling"] = self.action("cancel", key, cancelId=run)
            observed["flag"] = self.cancel.requested(run)
            observed["saved"] = json.loads(self.state.file.read_bytes())["jobs"][key]
            return "cancelled"

        self.work_once(transfer)
        self.assertEqual(observed["running"]["cancelId"], run)
        self.assertTrue(observed["flag"])
        self.assertEqual(observed["cancelling"]["stage"], "running")
        self.assertTrue(observed["cancelling"]["cancelling"])
        self.assertFalse(observed["cancelling"]["auto"])
        self.assertFalse(observed["saved"]["auto"])
        wait = self.state.current["waiting"]["101"]
        self.assertTrue(wait["paused"])
        self.assertEqual(wait["episodes"], [1, 2])
        with self.state.ready:
            self.state.checked("101", wait, {"available": [1], "signatures": {"1": "new"}})
        final = self.action()
        self.assertEqual(final["stage"], "cancelled")
        self.assertFalse(final.get("cancelling"))
        self.assertFalse(final.get("cancelId"))
        self.assertFalse(self.state.imports)
        self.assertFalse(self.cancel.requested(run))
        self.jobs["101"]["next"] = 0
        with patch.object(self.state, "enqueue") as enqueue:
            self.state.reconcile()
            enqueue.assert_not_called()

    def test_restart_after_marker_but_before_state_save_keeps_other_job_runnable(self):
        one = self.episode(1)
        two = self.episode(2)
        self.running(one)
        self.running(two)
        self.state.arm("101", [1, 2, 3], {"1": "old"}, {}, auto=True)
        self.state.save()
        self.cancel.request(one["run"])
        recovered = self.sync.State(self.private)
        members = recovered.current["jobs"]["101"]["parts"]
        self.assertEqual(members["1"]["stage"], "cancelled")
        self.assertEqual(members["2"]["stage"], "queued")
        self.assertEqual(recovered.next_job(), ("101", members["2"]))
        wait = recovered.current["waiting"]["101"]
        self.assertEqual(wait["episodes"], [2, 3])
        self.assertNotIn("1", wait["tried"])

    def test_already_published_files_survive_late_cancel_even_if_worker_reports_failure(self):
        for result, expected in (("failed", "cancelled"), ("stored", "stored")):
            with self.subTest(result=result):
                queued = self.action("download")
                run = queued["cancelId"]
                report = {
                    "run": run,
                    "updated": self.sync.ts(),
                    "stage": "downloading",
                    "goal": [1, 2],
                    "done": [1],
                    "active": [2],
                    "failed": [2] if result == "failed" else [],
                    "signatures": {"2": "private"},
                }
                (self.base / "101.json").write_text(json.dumps(report), encoding="utf-8")

                def finish_after_stop(key, job, status=result):
                    self.action("cancel", key, cancelId=job["run"])
                    return status

                self.work_once(finish_after_stop)
                final = self.action()
                self.assertEqual(final["stage"], expected)
                self.assertEqual(final["progress"]["done"], [1])
                self.assertNotIn("signatures", final["progress"])
                self.assertEqual(self.state.imports[-1][1]["done"], [1])
                self.assertNotIn("101", self.state.current.get("waiting", {}))
                self.assertFalse(self.cancel.requested(run))
                if expected == "cancelled":
                    self.assertEqual(final["progress"]["active"], [])
                    self.assertEqual(final["progress"]["failed"], [])

    def test_episode_token_cannot_target_a_sibling_or_newer_group(self):
        first = self.episode(1)
        old_group = self.action()["cancelId"]
        second = self.episode(2)
        public = self.action()
        self.assertNotEqual(old_group, public["cancelId"])
        self.assertEqual(public["cancelId"], self.jobs["101"]["run"])
        self.assertEqual(self.units(public)[1]["cancelId"], first["run"])
        self.assertEqual(self.units(public)[2]["cancelId"], second["run"])
        for fields in (
            {"cancelId": old_group},
            {"ep": 1, "cancelId": second["run"]},
            {"ep": 2, "cancelId": first["run"]},
            {"ep": 9, "cancelId": first["run"]},
            {"ep": True, "cancelId": first["run"]},
        ):
            with self.subTest(fields=fields), self.assertRaises(self.sync.Reject):
                self.action("cancel", **fields)
        self.assertEqual((first["stage"], second["stage"]), ("queued", "queued"))
        self.action("cancel", ep=1, cancelId=first["run"])
        replacement = self.episode(1)
        with self.assertRaises(self.sync.Reject):
            self.action("cancel", ep=1, cancelId=first["run"])
        self.assertEqual(replacement["stage"], "queued")
        self.assertEqual(second["stage"], "queued")

    def test_single_cancellation_does_not_mark_whole_group_until_all_active_parts_cancel(self):
        first = self.episode(1)
        second = self.episode(2)
        third = self.episode(3)
        unrelated = self.episode(1, "102")
        self.running(first)
        self.running(second)
        public = self.action("cancel", ep=1, cancelId=first["run"])
        items = self.units(public)
        self.assertTrue(items[1]["cancelling"])
        self.assertEqual(items[1]["stage"], "running")
        self.assertFalse(public.get("cancelling"))
        self.assertTrue(self.cancel.requested(first["run"]))
        self.assertFalse(self.cancel.requested(second["run"]))
        self.assertFalse(items[2].get("cancelling"))
        self.assertEqual(items[3]["stage"], "queued")
        self.assertIsNone(self.state.next_job())
        public = self.action("cancel", cancelId=public["cancelId"])
        self.assertTrue(public["cancelling"])
        self.assertEqual(public["stage"], "running")
        self.assertEqual(third["stage"], "cancelled")
        self.assertTrue(self.cancel.requested(second["run"]))
        self.assertTrue(self.units(public)[2]["cancelling"])
        self.assertEqual(unrelated["stage"], "queued")
        self.assertFalse(self.cancel.requested(unrelated["run"]))

    def test_group_with_completed_members_preserves_downloaded_files_and_progress(self):
        finished = self.episode(1)
        running = self.episode(2)
        queued = self.episode(3)
        finished.update(stage="stored", final={"goal": [1], "done": [1]})
        self.running(running)
        original = deepcopy(finished)
        public = self.action()
        self.assertFalse(self.units(public)[1].get("cancelId"))
        with self.assertRaises(self.sync.Reject):
            self.action("cancel", ep=1, cancelId=finished["run"])
        active = self.action("cancel", cancelId=public["cancelId"])
        self.assertEqual(active["progress"]["done"], [1])
        self.assertTrue(active["cancelling"])
        self.assertEqual(self.units(active)[3]["stage"], "cancelled")
        self.assertNotIn(3, active["progress"]["goal"])
        self.assertNotIn(3, active["progress"]["failed"])
        self.assertEqual(queued["stage"], "cancelled")
        self.assertTrue(self.cancel.requested(running["run"]))
        self.assertFalse(self.cancel.requested(finished["run"]))
        self.assertEqual(finished, original)
        running["stage"] = "cancelled"
        self.state.summarize(self.jobs["101"])
        complete = self.action()
        self.assertEqual(complete["stage"], "stored")
        self.assertFalse(complete.get("cancelId"))
        self.assertFalse(complete.get("cancelling"))
        self.assertEqual(complete["progress"]["done"], [1])

    def test_terminal_tasks_cannot_be_cancelled(self):
        run = self.action("download")["cancelId"]
        for stage in ("checking", "stored", "library", "current", "partial", "failed"):
            with self.subTest(stage=stage):
                self.jobs["101"]["stage"] = stage
                self.assertFalse(self.action().get("cancelId"))
                with self.assertRaises(self.sync.Reject):
                    self.action("cancel", cancelId=run)
                self.assertFalse(self.cancel.requested(run))
                self.assertEqual(self.jobs["101"]["stage"], stage)

    def test_cancelled_source_retry_does_not_return_when_a_new_link_arrives(self):
        k = "101"
        self.state.arm(k, [2, 3], {"2": "old", "3": "old"}, {}, auto=True)
        wait = self.state.current["waiting"][k]
        with self.state.ready:
            self.state.enqueue(k, "episode", {"ep": 2}, source_retry=True)
        part = self.jobs[k]["parts"]["2"]
        self.action("cancel", ep=2, cancelId=part["run"])
        self.assertEqual(self.state.current["waiting"][k]["episodes"], [3])
        self.state.after_source_job(
            k, part, {"failed": [2], "absent": [2], "signatures": {"2": "old"}}
        )
        # Replay a stale preview against the watch object an in-flight check captured.
        available = {"available": [2, 3], "signatures": {"2": "new", "3": "new"}}
        with self.state.ready:
            self.state.checked(k, wait, available)
            current = self.state.current["waiting"][k]
            if current is not wait:
                self.state.checked(k, current, available)
        self.assertEqual(self.action()["progress"]["queued"], [3])
        self.assertEqual(self.state.current["waiting"][k]["episodes"], [3])

    def test_cancelling_all_queued_retries_drops_only_the_selected_episodes(self):
        k = "101"
        self.state.arm(k, [1, 2, 5], {}, {}, auto=True)
        with self.state.ready:
            for n in (1, 2):
                self.state.enqueue(k, "episode", {"ep": n}, source_retry=True)
        cancelled = self.action("cancel", cancelId=self.action()["cancelId"])
        self.assertEqual(cancelled["stage"], "cancelled")
        self.assertEqual(cancelled["progress"]["goal"], [])
        self.assertEqual(cancelled["progress"]["failed"], [])
        self.assertEqual({u["stage"] for u in self.units(cancelled).values()}, {"cancelled"})
        self.assertTrue(all(not u.get("cancelId") for u in self.units(cancelled).values()))
        self.assertEqual(self.state.current["waiting"][k]["episodes"], [5])
        self.assertIsNone(self.state.next_job())


if __name__ == "__main__":
    unittest.main()

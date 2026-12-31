"""Offline inventory tests. No service, network, account, or media data required."""

import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

CRAWLER = Path(__file__).resolve().parents[1] / "server" / "shelf_crawl.py"
TOKEN = dict(ticket="opaque")
EMPTY = dict(error="empty")
FINISH = dict(rows=[], more=False)
NETWORK = dict(error="network")


class CrawlIsolationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        deps = {
            "shelf_match": SimpleNamespace(
                PR=self.home / "private",
                DATA=self.home,
                CONTAINER="unused",
                read=lambda path: json.loads(path.read_bytes()),
                share=bool,
            ),
            "shelf_links": SimpleNamespace(ref=str, ident=str, canonical=str),
            "settings": SimpleNamespace(EMBEDDED=True),
            "fcntl": Mock(),
        }
        spec = importlib.util.spec_from_file_location("offline_crawl", CRAWLER)
        self.c = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, deps):
            spec.loader.exec_module(self.c)
        self.c.HOME.mkdir()
        self.now = 1700000000
        self.c.time = SimpleNamespace(time=lambda: self.now)
        self.c.busy = Mock(return_value=False)
        self.c.request = Mock(side_effect=AssertionError("Unexpected request"))
        self.c.sources = lambda: self.urls
        self.urls = {"old": "A", "new": "B"}
        (self.home / "anime_catalog_enriched.json").write_text("[]")
        self.path = self.home / "crawl.db"
        self.key = self.ticket = ""
        self.progress = self.c.dump(
            dict(
                todo=[["bad", "unreadable", 1], ["ok", "next", 1]],
                seen=["bad", "ok"],
                folders={"first": [["first.mkv", 1]]},
                pages=1,
            )
        )

    def open_db(self):
        self.db = self.c.database(self.path)
        self.addCleanup(self.db.close)
        self.c.seed(self.db)

    def row(self, key="old"):
        return self.db.execute("select * from links where k=?", (key,)).fetchone()

    def step(self):
        self.key, self.ticket, reason, until = self.c.step(
            self.db, self.urls, self.key, self.ticket
        )
        result = self.c.status(self.db, reason, until)
        self.now = until
        return result

    def test_migrate_resume_skip_unreadable_page_and_refresh(self):
        # Reproduce a pre-upgrade global pause with a saved per-folder cursor.
        with contextlib.closing(sqlite3.connect(self.path)) as db, db:
            db.executescript("""
                create table links(k text primary key,priority int,live int default 1,
                  state text default 'pending',due int default 0,stamp int default 0,
                  tries int default 0,progress text);
                create table gate(id int primary key,reason text,until int,errors int);
                insert into gate values(1,'network',2000000000,38);
            """)
            db.execute(
                "insert into links values('old',0,1,'deferred',2000000000,0,39,?)", (self.progress,)
            )
        snap = self.c.HOME / "old.json"
        self.c.write(snap, dict(stamp=self.now - 1, folders={"previous": [["kept.mkv", 9]]}))
        self.open_db()
        self.assertEqual(self.row()["progress"], self.progress)
        status = self.c.status(self.db, "ready", 0)
        self.assertEqual(
            (status["isolated"], status["retryAt"], status["nextDue"]), (1, self.now, self.now)
        )
        self.c.request.side_effect = [
            TOKEN,
            FINISH,
            TOKEN,
            EMPTY,
            EMPTY,
            dict(rows=[["", "last.mkv", 5]], more=False),
            TOKEN,
            FINISH,
        ]
        for _ in range(6):
            status = self.step()
        calls = self.c.request.call_args_list
        self.assertEqual([c.args[0] for c in calls], ["B", "B", "A", "A", "A", "A"])
        self.assertEqual([c.args[2] for c in calls[-3:]], ["bad", "bad", "ok"])
        self.assertEqual(status["states"], {"done": 1, "partial": 1})
        self.assertEqual((status["omitted"], status["isolated"], status["retryAt"]), (1, 0, 0))
        self.assertNotIn("opaque", str(status))
        self.assertEqual(status["nextDue"], self.row()["due"])
        record = self.c.read(snap)
        self.assertTrue(record["partial"])
        self.assertEqual(set(record["folders"]), {"first", "previous", "next"})
        self.assertEqual(self.c.read(self.c.HOME / "inactive.json"), [])
        self.now = self.row()["due"]
        self.step()
        self.assertEqual(self.step()["omitted"], 0)
        self.assertEqual(self.row()["state"], "done")
        self.assertNotIn("partial", self.c.read(snap))

    def test_backoff_and_only_one_restart(self):
        self.open_db()
        self.db.execute("update links set progress=? where k='old'", (self.progress,))
        self.c.request.side_effect = (
            [TOKEN, NETWORK, TOKEN, FINISH]
            + [TOKEN, NETWORK] * 2
            + [
                TOKEN,
                dict(rows=[["bad", "unreadable", 0]], more=False),
                NETWORK,
            ]
            + [TOKEN, NETWORK] * 5
        )
        self.step()
        status = self.step()
        self.assertEqual(status["retryAt"], self.row()["due"])
        self.assertNotEqual(status["reason"], "network")
        self.assertEqual(self.row()["progress"], self.progress)
        self.step()
        self.step()
        self.assertEqual(self.row("new")["state"], "done")
        for _ in range(2):
            self.now = self.row()["due"]
            self.step()
            status = self.step()
        self.assertEqual(status["isolated"], 1)
        self.assertEqual(self.row()["progress"], self.progress)
        self.now = self.row()["due"]
        self.step()
        self.step()
        self.assertEqual(self.c.request.call_args.args[2], "")
        self.step()
        for _ in range(5):
            self.now = self.row()["due"]
            self.step()
            self.step()
            self.assertEqual(self.c.request.call_args.args[2], "bad")
        self.assertEqual(self.row()["state"], "deferred")
        self.assertGreater(self.row()["due"] - self.now, 29 * self.c.DAY)
        self.assertEqual(self.db.execute("select reason from gate").fetchone()[0], "")

    def test_blank_token_does_not_pin_the_front_of_the_queue(self):
        self.open_db()
        self.c.request.side_effect = [dict(ticket=""), TOKEN, FINISH]
        self.step()
        self.assertEqual(self.row()["state"], "deferred")
        self.step()
        self.step()
        self.assertEqual(self.row("new")["state"], "done")

    def test_invalid_checkpoint_isolated_before_io(self):
        self.open_db()
        self.db.execute("update links set progress='{}' where k='old'")
        self.step()
        self.c.request.assert_not_called()
        self.assertEqual(self.row()["restart"], 1)
        self.c.request.side_effect = [TOKEN, FINISH]
        self.step()
        self.step()
        self.assertEqual(self.row("new")["state"], "done")

    def test_account_gates_survive_restart(self):
        self.open_db()
        self.c.request.side_effect = [
            dict(error="rate", delay=2 * self.c.DAY),
            dict(error="verify"),
        ]
        for expected in ("rate", "verify"):
            start = self.now
            status = self.step()
            self.assertEqual(status["reason"], expected)
            self.assertGreaterEqual(self.now - start, 2 * self.c.DAY)
            until = self.now
            self.db.close()
            self.open_db()
            self.now = start + 100
            self.assertEqual(self.c.status(self.db, "ready", 0)["reason"], expected)
            self.assertEqual(self.step()["reason"], expected)
            self.assertEqual(self.now, until)
        self.assertEqual(self.c.request.call_count, 2)

    def test_busy_interval_and_rolling_limits(self):
        self.open_db()
        self.c.busy.return_value = True
        self.assertEqual(self.step()["reason"], "busy")
        self.c.busy.return_value = False
        gap, _, _ = self.c.INITIAL
        self.db.execute("insert into calls values(?)", (self.now,))
        self.assertEqual(self.c.budget(self.db, self.now), ("interval", self.now + gap))
        self.c.INITIAL = (gap, 1, 2)
        self.now += gap
        self.assertEqual(self.step()["reason"], "hour")
        self.db.execute("insert into calls values(?)", (self.now - 10,))
        self.assertEqual(self.step()["reason"], "day")
        self.c.request.assert_not_called()

    def test_empty_page_is_distinct_from_a_transport_error(self):
        client = Mock(BASE_URL="offline")
        client.extract_url.return_value = ("source", "", "root", None)
        response = client._send_request.return_value
        response.status_code = 200
        response.json.return_value = dict(code=0, data=dict(list=[]), metadata=dict(_total=1))
        body = dict(url="placeholder", ticket="opaque", fid="folder", page=1)
        module = SimpleNamespace(Quark=lambda *_: client)
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.dict(sys.modules, {"quark_auto_save": module}))
            stack.enter_context(patch.object(sys, "path", sys.path.copy()))
            stack.enter_context(patch.object(sys, "stdin", io.StringIO(json.dumps(body))))
            stream = stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            exec(self.c.PAGE, {"open": lambda *_: io.StringIO('{"cookie":[""]}')})
        self.assertEqual(json.loads(stream.getvalue()), EMPTY)


if __name__ == "__main__":
    unittest.main()

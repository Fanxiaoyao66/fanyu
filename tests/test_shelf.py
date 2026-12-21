"""All integration tests use a fresh private directory, no external credentials."""

import gzip
import http.client
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "server"
sys.path.insert(0, str(SERVER))


class ShelfTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.env = patch.dict(
            os.environ,
            {
                "FANYU_HOME": cls.tmp.name,
                "FANYU_DOWNLOADS": "0",
                "JELLYFIN_URL": "",
                "FANYU_CATALOG": str(ROOT / "catalog/catalog_enriched.json"),
                "FANYU_NETWORKS": "127.0.0.0/8",
                "FANYU_HOSTS": "",
            },
        )
        cls.env.start()
        cls.addClassCleanup(cls.env.stop)
        import fanyu

        cls.shelf = fanyu
        fanyu.initialize()
        cls.server = fanyu.PrivateServer(("127.0.0.1", 0), fanyu.Shelf)
        cls.addClassCleanup(cls.server.server_close)
        cls.server.state = fanyu.State()
        assert cls.server.state.scan()
        cls.key = cls.server.state.key
        cls.origin = "http://127.0.0.1:%d" % cls.server.server_port
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.addClassCleanup(cls.server.shutdown)

    def http(self, path, body=None, **headers):
        with closing(
            http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        ) as conn:
            conn.request(
                "GET" if body is None else "POST",
                path,
                None if body is None else json.dumps(body),
                headers,
            )
            r = conn.getresponse()
            return r.status, r.read()

    def personal(self, action, key=None, origin=None, **params):
        headers = {
            "Origin": origin or self.origin,
            "Content-Type": "application/json",
            "X-Shelf-Key": key or self.key,
        }
        return self.http("/api/personal", dict(action=action, **params), **headers)

    def test_static_map_and_catalog(self):
        for path in ("/", "/app.js", "/theme.css", "/personal.js", "/mark.svg"):
            self.assertEqual(self.http(path)[0], 200)
        for path in (
            "/private/access.key",
            "/../private/access.key",
            "/catalog/catalog.json",
            "/server/settings.py",
            "/data/anime_catalog_enriched.json",
        ):
            self.assertEqual(self.http(path)[0], 404)
        code, data = self.http("/catalog.js", **{"Accept-Encoding": "gzip"})
        self.assertEqual(code, 200)
        raw = gzip.decompress(data)
        for needle in (
            b"pan.quark.cn",
            b'"quark"',
            self.key.encode(),
            b'"folder"',
            b'"saved"',
            b'"recent"',
            b'"cookie"',
        ):
            self.assertNotIn(needle, raw)
        page = json.loads(raw.split(b"=", 1)[1][:-1])
        self.assertGreater(len(page["items"]), 2000)
        self.assertGreater(len(page["tagGroups"]), 150)
        self.assertTrue(all(x["id"] == x["ids"][2] and len(x["r"]) == 4 for x in page["items"]))
        self.assertEqual(len(page["items"]), len(self.server.state.idx))

    def test_access_and_opt_in(self):
        self.assertEqual(self.personal("status", key="invalid")[0], 401)
        self.assertEqual(self.personal("status", origin="https://example.org")[0], 403)
        self.assertEqual(self.http("/", Host="example.org")[0], 403)
        self.assertEqual(self.personal("download", id="400602")[0], 409)
        self.assertEqual(self.personal("episode", id="400602", ep=1)[0], 409)
        self.assertEqual(self.personal("waitStart", id="400602")[0], 409)
        self.assertEqual(self.server.state.current["jobs"], {})

    def test_cross_device_state_survives_restart(self):
        code, _ = self.personal("watch", id="400602", value=True)
        self.assertEqual(code, 200)
        for i, op in enumerate(("save", "visit", "remove", "save")):
            code, _ = self.personal("activity", op=op, id=400602, uid=f"{i % 3:024x}")
            self.assertEqual(code, 200)
        self.shelf.initialize()
        state = self.shelf.State()
        self.assertIn("400602", state.current["manual"])
        self.assertEqual(state.key, self.key)
        self.assertEqual(state.activity.snapshot()["recent"], [400602])
        self.assertEqual(state.activity.snapshot()["saved"], [])

    def test_jellyfin_season_without_a_movie_library(self):
        from shelf_jf import Client, JF_TV
        from shelf_episodes import missing

        show = self.server.state.idx["400602"]

        def reply(path, *args, **kwargs):
            if path.endswith("/Views"):
                return {"Items": [{"Name": JF_TV, "Id": "tv"}]}
            if "IncludeItemTypes=Series" in path:
                rows = [dict(Id="show", Name=show["n"], ProviderIds={"Tmdb": show["tid"]})]
            else:
                rows = [
                    dict(
                        Id=str(i),
                        SeriesId="show",
                        IndexNumber=i,
                        ParentIndexNumber=1,
                        UserData={"Played": i == 1},
                    )
                    for i in (1, 3)
                ]
            return {"Items": rows, "TotalRecordCount": len(rows)}

        with (
            patch("shelf_jf.jf.jf_auth", return_value=("test", "user")),
            patch("shelf_jf.jf.jf_req", side_effect=reply),
        ):
            snapshot = Client().load({"400602": show})
        row = snapshot["library"]["400602"]
        self.assertEqual((row["count"], row["total"]), (1, 2))
        self.assertIn(2, missing(show, row))
        self.assertFalse(row["done"])

    def test_missing_and_title_fallback(self):
        from shelf_episodes import missing
        from shelf_titles import filename

        x = {"movie": False, "ep": 6, "st": "FINISHED"}
        local = dict(episodes=[[1], [3]], disk=[4])
        self.assertEqual(missing(x, local), [2, 5, 6])
        x["st"] = "RELEASING"
        self.assertEqual(missing(x, local), [2])
        self.assertEqual(filename("标题 - S02E04", "第4集", ".mkv"), "标题 - S02E04.mkv")
        self.assertEqual(filename("标题 - S02E04", "雨后", ".mkv"), "标题 - S02E04 - 雨后.mkv")

    def test_offline_recommendations(self):
        result = subprocess.run(
            [sys.executable, "-X", "utf8", str(SERVER / "anime_reco.py"), "preview", "2"],
            capture_output=True,
            timeout=50,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("[1]".encode(), result.stdout)
        self.assertFalse((self.shelf.DATA / "anime_reco_state.json").exists())

    @unittest.skipUnless(sys.platform == "linux", "Linux queue worker")
    def test_quark_guard_and_locking(self):
        import shelf_pipeline, shelf_crawl, shelf_autodl, quark_worker

        self.assertEqual(quark_worker.parse_flags(["--shelf-ep", "3"]), {"shelf-ep": "3"})
        with self.assertRaises(ValueError):
            shelf_pipeline.execute(quark_worker, ["--shelf-id", "400602"], shelf_autodl.film_choice)
        self.assertTrue(shelf_crawl.sources())


if __name__ == "__main__":
    unittest.main()

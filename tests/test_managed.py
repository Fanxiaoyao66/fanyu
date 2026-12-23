"""Exercise the managed HTTP boundary using a disposable, account-free installation."""

from contextlib import closing
from pathlib import Path
import http.client
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.version_info >= (3, 11), "The managed image uses Python 3.12")
class ManagedServer(unittest.TestCase):
    @classmethod
    def integrations(cls):
        return {}

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.private = Path(folder.name) / "private"
        clean = {
            k: v for k, v in os.environ.items() if not k.startswith(("FANYU_", "JELLYFIN_", "TMDB_"))
        }
        clean.update(FANYU_MANAGED="1", FANYU_HOME=folder.name, FANYU_PORT="0", PYTHONUTF8="1")
        clean.update(cls.integrations())
        proc = subprocess.Popen(
            [sys.executable, "-u", str(ROOT / "server/fanyu.py")],
            stdout=subprocess.PIPE,
            encoding="utf8",
            env=clean,
        )
        cls.addClassCleanup(proc.stdout.close)
        cls.addClassCleanup(proc.wait, timeout=8)
        cls.addClassCleanup(proc.kill)
        for line in proc.stdout:
            match = re.search(r"127\.0\.0\.1:(\d+)", line)
            if match:
                cls.port = int(match[1])
                cls.origin = f"http://127.0.0.1:{cls.port}"
                break
        else:
            raise AssertionError("Failed to start the managed server")

    def call(self, path, status, body=None, cookie="", **headers):
        with closing(http.client.HTTPConnection("127.0.0.1", self.port, timeout=8)) as conn:
            conn.request(
                "GET" if body is None else "POST",
                path,
                None if body is None else json.dumps(body),
                {
                    "Content-Type": "application/json",
                    "Origin": self.origin,
                    "Cookie": cookie,
                    "Connection": "close",
                    **headers,
                },
            )
            response = conn.getresponse()
            self.assertEqual(response.status, status, path)
            return response.read(), response.getheader("Set-Cookie", "")


class ManagedTests(ManagedServer):
    def test_access_and_settings(self):
        self.call("/", 303)
        self.call("/settings", 303)
        self.call("/catalog.js", 401)
        self.call("/api/player", 401, {"action": "recent"})
        self.call("/api/settings", 401, {"op": "state"})
        self.call("/healthz", 403, Host="example.org")
        self.call("/auth/login", 403, {}, Origin="https://example.org")
        boot = self.private / "setup.code"
        password = secrets.token_urlsafe(24)
        setup = dict(op="setup", password=password, code=boot.read_text())
        self.call("/auth/login", 409, {**setup, "code": "invalid"})
        self.call("/auth/login", 409, {**setup, "password": "tiny"})
        _, header = self.call("/auth/login", 200, setup)
        self.assertIn("HttpOnly", header)
        self.assertIn("SameSite=Strict", header)
        cookie = header.split(";")[0]
        self.assertFalse(boot.exists())
        self.assertNotIn(password, (self.private / "owner.json").read_text())
        self.call("/auth/login", 409, setup)
        self.call("/settings", 200, cookie=cookie)
        for asset in ("player.css", "player.js", "hls.min.js", "ass.min.js"):
            self.call("/" + asset, 200, cookie=cookie)
        self.call("/api/player", 403, {"action": "recent"}, cookie, Origin="https://example.org")
        body, _ = self.call("/api/player", 200, {"action": "recent"}, cookie)
        self.assertEqual(json.loads(body)["recent"], [])
        self.call("/private/owner.json", 404, cookie=cookie)
        data, _ = self.call("/api/settings", 200, {"op": "state"}, cookie)
        config = json.loads(data)
        self.assertGreater(config["titles"], 2000)
        self.assertFalse(config["downloads"])
        self.assertFalse(config["values"]["scan"])
        for key in ("tmdb", "cookie", "password"):
            self.assertNotIn(key, config["values"])
        for bad in (
            {"tvDir": "../escape"},
            {"movieDir": "tv"},
            {"download": True},
            {"scan": True},
            {"url": "http://user:pass@example.org"},
            {"tmdb": "bad key"},
            {"cookie": "a=b\nc=d"},
        ):
            self.call("/api/settings", 409, dict(op="save", values=bad), cookie)
        self.assertFalse((self.private / "preferences.json").exists())
        self.call("/api/personal", 409, dict(action="download", id="400602"), cookie)
        self.call("/auth/logout", 200, {}, cookie)
        self.call("/catalog.js", 401, cookie=cookie)
        _, new = self.call(
            "/auth/login",
            200,
            dict(op="login", password=password),
            Origin=self.origin.replace("http:", "https:"),
        )
        self.assertIn("Secure", new)
        self.call("/catalog.js", 200, cookie=new.split(";")[0])


if __name__ == "__main__":
    unittest.main()

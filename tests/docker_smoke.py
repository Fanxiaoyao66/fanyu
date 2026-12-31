"""Offline checks for a disposable image. See the Docker workflow."""

import json, time, os, subprocess, http.client, secrets
from pathlib import Path

assert os.getenv("FANYU_TEST_CONTAINER") == "1", "Only run on a fresh, disposable test instance"


def req(p, b=None, cookie=None, expected=200):
    client = http.client.HTTPConnection("127.0.0.1", 8789, timeout=8)
    hdr = {"Origin": "http://127.0.0.1:8789", "Content-Type": "application/json"}
    if cookie:
        hdr["Cookie"] = cookie
    client.request("GET" if b is None else "POST", p, json.dumps(b) if b is not None else None, hdr)
    r = client.getresponse()
    data = r.read()
    client.close()
    assert r.status == expected, (p, r.status)
    if p.startswith("/auth/login"):
        return r.getheader("Set-Cookie").split(";")[0]
    return json.loads(data) if data and p.startswith(("/auth", "/api", "/health")) else len(data)


for i in range(40):
    try:
        req("/healthz")
        break
    except OSError:
        time.sleep(0.25)
req("/", expected=303)
req("/catalog.js", expected=401)
req("/api/settings", {"op": "state"}, expected=401)
key = secrets.token_urlsafe(24)
c = req(
    "/auth/login", dict(op="setup", code=Path("/data/private/setup.code").read_text(), password=key)
)
for p in ("/", "/settings", "/console.js", "/theme.css", "/mode.js", "/catalog.js"):
    assert req(p, cookie=c) > 10


# Check that both the starter identity fix and the optional batch tool ship in the image.
import shelf_audit_import as batch
from shelf_seasons import local_numbers
from shelf_segments import refresh, span

assert span(dict(ids=[None, None, None, "tv/111/season/2/episode/14"], ep=13)) == ("111", 2, 14, 26)
assert refresh() is False
assert "data-score-band" in Path("/app/server/app.js").read_text()
assert "data-score-band" in Path("/app/server/theme.css").read_text()
assert "tip.dataset.reviewTab" not in Path("/app/server/app.js").read_text()

starter = {str(x["id"]): x for x in batch.page()["items"]}
for k, (_, aid, mid) in batch.FIXES.items():
    assert starter[k]["ids"][:2] == [aid, mid]
assert local_numbers([(13, "a"), (14, "b")], 12, 12) == [(1, "a"), (2, "b")]
assert local_numbers([(13, "a")], 24, 12) == []
assert not Path("/data/private/audit-v1.json").exists()


def api(name, **kw):
    return req("/api/settings", dict(op=name, **kw), c)


print("catalog", api("state")["titles"])
assert api("state")["values"]["kdocs"] is False
assert not req("/api/personal", {"action": "catalogHistory"}, c)["runs"]
import shelf_history as history

with history.connect() as db:
    rid = history.begin(db, "manual")
    history.finish(db, rid, "failed", "offline fixture")
    week = db.execute("select week from runs where id=?", (rid,)).fetchone()[0]
# Use the installed headless browser against a synthetic public table, offline.
from playwright.sync_api import sync_playwright
from kdocs_reader import SAMPLE

with sync_playwright() as p:
    browser = p.chromium.launch(
        executable_path="/usr/bin/chromium-headless-shell", args=["--disable-dev-shm-usage"]
    )
    page = browser.new_page()
    page.set_content(
        '<div class="otl-scroll-container"><div class="otl-main-editor">'
        '<h1>A</h1><table><tr><td><a href="https://pan.quark.cn/s/TEST00000001">'
        "Test title</a></td></tr></table></div></div>"
    )
    data = page.evaluate(SAMPLE)
    assert data["rows"] == [["Test title", "https://pan.quark.cn/s/TEST00000001"]]
    browser.close()
print("Chromium and KDocs table reader passed")
api("recommend")
for i in range(45):
    d = api("state")
    if not d["maintenance"]["running"]:
        break
    time.sleep(0.25)
print("picks", d["maintenance"]["picks"])
assert d["maintenance"]["picks"] == 24
val = secrets.token_hex(16)
ack = api("save", values={"tmdb": val, "movieDir": "Films"})
assert ack["reload"]
time.sleep(1)
for i in range(45):
    try:
        d = api("state")
        if d["hasTmdb"]:
            break
    except (OSError, http.client.HTTPException):
        pass
    time.sleep(0.5)
assert d["hasTmdb"] and val not in str(d) and d["values"]["movieDir"] == "Films"
saved = req("/api/personal", {"action": "catalogHistory", "week": week}, c)
assert saved["runs"][0]["id"] == rid and saved["runs"][0]["message"] == "offline fixture"
print("KDocs history survived the service restart")
assert req("/api/personal", {"action": "status"}, c)["downloads"] == False
req("/api/personal", {"action": "download", "id": "400602"}, c, 409)
req("/api/settings", {"op": "save", "values": {"movieDir": "../etc"}}, c, 409)
req("/auth/logout", {}, c)
req("/catalog.js", cookie=c, expected=401)
print("login, persisted settings, catalog, auth and download guards passed")
os.environ["FANYU_QUARK_CONFIG"] = "/data/private/quark_config.json"
for cmd in (
    ["python", "server/shelf_crawl.py", "--seed"],
    ["python", "server/quark/qsync_api.py", "listtasks"],
    [
        "python",
        "-c",
        'import shelf_series, shelf_pipeline, shelf_quark, prepare_model, shelf_crawl;compile(shelf_crawl.PAGE,"page","exec")',
    ],
):
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode:
        print(r.stderr.decode()[-400:])
    assert not r.returncode
print("integrations imported; seed only")

#!/usr/bin/env python3
"""Single writer. Private catalog overlay only. Run after initializing the web catalog."""

import os, sys, time, fcntl, traceback, subprocess, hashlib, shutil, gzip
from pathlib import Path

HERE = Path(__file__).resolve().parent
os.umask(0o077)
from sources import *
import platforms, indices, publish


def step(cmd):
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    subprocess.run([sys.executable, str(HERE / cmd)], check=True, env=env)


def getjson(url):
    r = requests.get(url, timeout=25)
    r.raise_for_status()
    return r.json()


def download(url, name, size_min=1, digest=None):
    assert url.startswith(("https://github.com/", "https://raw.githubusercontent.com/"))
    tmp = Path(name + ".part")
    subprocess.run(
        [
            "curl",
            "--proto",
            "=https",
            "--proto-redir",
            "=https",
            "--connect-timeout",
            "15",
            "--max-time",
            "600",
            "--retry",
            "1",
            "-fsSL",
            url,
            "-o",
            str(tmp),
        ],
        check=True,
    )
    assert tmp.stat().st_size >= size_min
    if digest:
        with tmp.open("rb") as f:
            assert hashlib.file_digest(f, "sha256").hexdigest() == digest.removeprefix("sha256:")
    if name.endswith(".json"):
        assert len(read(tmp)) >= 1
    os.replace(tmp, name)


def published(name):
    return getjson("https://api.github.com/repos/" + name + "/releases/latest")


def bangumi(ver):
    entry = max(
        (
            i
            for i in published("bangumi/archive")["assets"]
            if i["name"].endswith(".zip") and i["size"] > 200000000
        ),
        key=lambda x: x["name"],
    )
    date = entry["name"][5:15]
    dt.date.fromisoformat(date)
    if date > ver["bg"]:
        download(entry["browser_download_url"], "bgm.zip", entry["size"], entry.get("digest"))
        indices.archive()
        ver["bg"] = date


def anilist(ver):
    release = published("eiryui/AniList-DB-Dump")
    v = release["tag_name"].removeprefix("weekly-")
    dt.date.fromisoformat(v)
    if v > ver["al"]:
        asset = next(z for z in release["assets"] if z["name"].endswith(".duckdb"))
        manifest = next(z for z in release["assets"] if z["name"].startswith("SHA256SUMS"))
        download(manifest["browser_download_url"], "weekly.sha")
        expected = next(
            s.split()[0]
            for s in Path("weekly.sha").read_text().splitlines()
            if s.endswith(asset["name"])
        )
        download(asset["browser_download_url"], "week.duckdb", asset["size"], expected)
        step("weekly_al.py")
        ver["al"] = v


def mal(ver):
    prefix = "https://raw.githubusercontent.com/personalaccount5-oss/mal-anime-data/main/"
    meta = getjson(prefix + "manifest.json")
    old = (
        read("delta.json")
        if Path("delta.json").is_file()
        else dict(base_full_sync_epoch=-1, delta_epoch=-1)
    )
    if meta["full_sync_epoch"] != old["base_full_sync_epoch"]:
        download(
            prefix + "mal_catalog.db.gz", "mal.gz", meta["full_db_size_bytes"], meta["full_db_sha256"]
        )
        with gzip.open("mal.gz", "rb") as src, open("mal.db.new", "wb") as dst:
            shutil.copyfileobj(src, dst)
        os.replace("mal.db.new", "mal.db")
    if meta["daily_sync_epoch"] != old["delta_epoch"]:
        delta = getjson(prefix + "airing_delta.json")
        assert delta["base_full_sync_epoch"] == meta["full_sync_epoch"] and delta["items"]
        save("delta.json", delta)
    platforms.mal_index()
    ver["mal"] = dt.date.fromtimestamp(read("delta.json")["delta_epoch"]).isoformat()


def crosswalk(ver):
    for url, name, sz in [
        ("bangumi-data/bangumi-data/master/dist/data.json", "bgmdata.json", 5000000),
        ("LinkPass888/bangumi-mal/main/data/bangumi-mal.min.json", "ext.json", 240000),
        ("Fribb/anime-lists/master/anime-list-full.json", "fribb.json", 3000000),
    ]:
        download("https://raw.githubusercontent.com/" + url, name, sz)
    ver["links"] = dt.date.today().isoformat()


def run():
    lock = open("refresh.lock", "a")
    fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    now = dt.datetime.now()
    print(now, "refresh", sys.argv[1:], flush=True)
    weekly = (
        now.weekday() == 6
        or "--weekly" in sys.argv
        or not all(
            Path(name).is_file()
            for name in [
                "bg.json",
                "week.duckdb",
                "recent.json",
                "bgmdata.json",
                "fribb.json",
                "ext.json",
            ]
        )
    )
    versions = (
        read("versions.json")
        if Path("versions.json").is_file()
        else dict(al="", bg="", mal="", links="")
    )
    errors = []
    tasks = [mal] + ([anilist, bangumi, crosswalk] if weekly else [])
    if "--cached" not in sys.argv:
        for job in tasks:
            try:
                job(versions)
                save("versions.json", versions)
            except Exception as ex:
                errors.append(job.__name__ + ":" + type(ex).__name__)
                print(errors[-1], flush=True)
    if "--check" in sys.argv:
        print("sources", versions, errors)
        sys.exit(2 if errors else 0)
    if not all(Path(name).is_file() for name in ["bge/model_quantized.onnx", "bge/tokenizer.json"]):
        sys.exit("BGE model/tokenizer missing. See SETUP.md.")
    step("match.py")
    entries = list(read("selected.json").values())
    # Rotate the oldest items first. Readers always use the last validated version.
    if "--cached" not in sys.argv:

        def oldest(k):
            p = CACHE / (k + ".json")
            return p.stat().st_mtime if p.exists() else 0

        routes = {
            ("/".join(e["route"].split("/")[:2])).replace("/", "_") for e in entries if e.get("route")
        }
        for keys, kind, days, limit in [
            (routes, "tmdb", 7, 410),
            ({"bg_" + str(e["bg"]) for e in entries}, "bg", 14, 220),
        ]:
            if kind == "tmdb" and not os.getenv("TMDB_API_KEY"):
                continue
            stats = batch(sorted(keys, key=oldest), kind, days, limit)
            if sum(stats.values()) > 20 and stats["ok"] < sum(stats.values()) * 0.5:
                errors.append("network:" + kind)
    step("semantic.py")
    publish.publish("--dry" not in sys.argv)
    save(
        "last-run.json",
        dict(
            start=now.isoformat(),
            end=dt.datetime.now().isoformat(),
            versions=versions,
            errors=errors,
            dry="--dry" in sys.argv,
        ),
    )
    print("done", dt.datetime.now(), errors, flush=True)
    if errors:
        sys.exit(2)


if __name__ == "__main__":
    run()

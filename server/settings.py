"""Fanyu deployments use a single private directory outside the HTTP document map."""

import os, ipaddress, sys, json
from pathlib import Path

APP = Path(__file__).resolve().parent
STORE = Path(os.environ.get("FANYU_HOME", APP.parent / "runtime")).expanduser().resolve()
os.environ["FANYU_HOME"] = str(STORE)
PR, SITE, DATA = STORE / "private", STORE / "site", STORE / "data"
MANAGED = os.getenv("FANYU_MANAGED") == "1"
PREF = PR / "preferences.json"
MEDIA = Path(os.environ.get("FANYU_MEDIA", STORE / "media")).resolve()
QUARK_FILE = PR / "quark_config.json"
EMBEDDED = MANAGED or os.getenv("FANYU_QUARK_MODE") == "embedded"
if EMBEDDED:
    os.environ["FANYU_QUARK_CONFIG"] = str(QUARK_FILE)
if MANAGED:
    prefs = json.loads(PREF.read_bytes()) if PREF.exists() else {}
    for key, field in (
        ("JELLYFIN_URL", "url"),
        ("JELLYFIN_USER", "user"),
        ("JELLYFIN_PASSWORD", "password"),
        ("JELLYFIN_TV", "tv"),
        ("JELLYFIN_MOVIES", "movies"),
        ("JELLYFIN_TV_PATH", "jfPath"),
        ("JELLYFIN_MOVIE_PATH", "jfMoviePath"),
        ("TMDB_API_KEY", "tmdb"),
    ):
        if field in prefs:
            os.environ[key] = prefs[field]
    for field, var in (("tvDir", "FANYU_TV_DIR"), ("movieDir", "FANYU_MOVIE_DIR")):
        path = (MEDIA / prefs.get(field, "tv" if field == "tvDir" else "movies")).resolve()
        if MEDIA not in path.parents:
            raise ValueError("Invalid media folder")
        os.environ[var] = str(path)
    os.environ["FANYU_SCAN"] = "1" if prefs.get("scan") else "0"
    os.environ["FANYU_MEDIA_MANAGE"] = "1" if prefs.get("mediaManage") is True else "0"
    os.environ["FANYU_DOWNLOADS"] = "1" if prefs.get("download") and QUARK_FILE.exists() else "0"
ADDR = os.getenv("FANYU_BIND", "127.0.0.1")
PORT = int(os.getenv("FANYU_PORT", "8789"))


def values(key, default=""):
    return [v.strip() for v in os.getenv(key, default).split(",") if v.strip()]


HOSTS = {"localhost", "127.0.0.1", *[v.lower() for v in values("FANYU_HOSTS")]}
if ADDR != "0.0.0.0":
    HOSTS.add(ADDR.lower())
LAN = [ipaddress.ip_network(net) for net in values("FANYU_NETWORKS", "127.0.0.0/8")]
JELLYFIN = os.getenv("JELLYFIN_URL", "").rstrip("/")
JF_TV = os.getenv("JELLYFIN_TV", "动漫")
JF_MOVIES = values("JELLYFIN_MOVIES", "动漫电影,电影")
JF_ROOT = Path(os.getenv("JELLYFIN_TV_PATH", "/media/动漫"))
TV = Path(os.getenv("FANYU_TV_DIR", STORE / "media" / "tv")).resolve()
MOV = Path(os.getenv("FANYU_MOVIE_DIR", STORE / "media" / "movies")).resolve()
JF_MOV_ROOT = Path(os.getenv("JELLYFIN_MOVIE_PATH") or JF_ROOT.parent / MOV.name)
MEDIA_MANAGE = os.getenv("FANYU_MEDIA_MANAGE") == "1" and bool(JELLYFIN)
CONTAINER = os.getenv("FANYU_QUARK_CONTAINER", "quark-auto-save")
DOWNLOADS = os.getenv("FANYU_DOWNLOADS") == "1"
if DOWNLOADS and not (
    sys.platform == "linux" and JELLYFIN and TV.is_dir() and MOV.is_dir() and TV != MOV
):
    if not MANAGED:
        raise RuntimeError(
            "Downloads require Linux, Jellyfin and two distinct existing media directories."
        )
    DOWNLOADS = False
    os.environ["FANYU_DOWNLOADS"] = "0"


def quark_cmd(*args, stdin=False):
    if EMBEDDED:
        return [sys.executable, str(APP / "quark/qsync_api.py"), *args]
    return [
        "docker",
        "exec",
        *(["-i"] if stdin else []),
        CONTAINER,
        "python3",
        "/app/config/qsync_api.py",
        *args,
    ]

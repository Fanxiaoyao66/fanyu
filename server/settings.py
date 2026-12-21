"""Fanyu deployments use a single private directory outside the HTTP document map."""

import os, ipaddress, sys
from pathlib import Path

APP = Path(__file__).resolve().parent
STORE = Path(os.environ.get("FANYU_HOME", APP.parent / "runtime")).expanduser().resolve()
os.environ["FANYU_HOME"] = str(STORE)
PR, SITE, DATA = STORE / "private", STORE / "site", STORE / "data"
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
CONTAINER = os.getenv("FANYU_QUARK_CONTAINER", "quark-auto-save")
DOWNLOADS = os.getenv("FANYU_DOWNLOADS") == "1"
if DOWNLOADS and not (
    sys.platform == "linux" and JELLYFIN and TV.is_dir() and MOV.is_dir() and TV != MOV
):
    raise RuntimeError("Downloads require Linux, Jellyfin and two distinct existing media directories.")

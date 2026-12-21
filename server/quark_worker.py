"""Dedicated worker for the shelf queue. No administrative tracking commands."""

import sys
from settings import DOWNLOADS

UA_DL = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


def parse_flags(argv):
    if len(argv) % 2 or any(not k.startswith("--") for k in argv[::2]):
        raise ValueError("Invalid queue arguments")
    return {k[2:]: v for k, v in zip(argv[::2], argv[1::2])}


if __name__ == "__main__":
    if not DOWNLOADS or sys.argv[1:2] != ["autodl"]:
        raise SystemExit("Quark worker disabled")
    from shelf_autodl import run

    run(sys.modules[__name__], sys.argv[2:])

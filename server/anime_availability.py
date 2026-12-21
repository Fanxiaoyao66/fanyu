"""Read the Quark catalog and check media files on the mounted anime libraries."""

import argparse
import json
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

from settings import TV, MOV

ROOTS = (TV, MOV)
VIDEO = {
    ".avi",
    ".m4v",
    ".mkv",
    ".mov",
    ".mp4",
    ".mpeg",
    ".mpg",
    ".m2ts",
    ".ts",
    ".webm",
    ".wmv",
    ".iso",
    ".vob",
    ".flv",
    ".rmvb",
}


def normalized(value):
    return "".join(ch for ch in unicodedata.normalize("NFKC", value).casefold() if ch.isalnum())


def catalog(terms):
    matches = {}
    errors = []
    for term in terms:
        try:
            result = subprocess.run(
                [sys.executable, str(Path(__file__).with_name("anime_reco.py")), "find", term],
                capture_output=True,
                text=True,
                check=True,
                timeout=45,
            )
            for row in json.loads(result.stdout):
                matches[row["quark"]] = row
        except (subprocess.SubprocessError, ValueError, OSError, KeyError) as err:
            errors.append(type(err).__name__)
    return {"candidates": list(matches.values()), "errors": errors}


def local(terms):
    keys = set(filter(None, map(normalized, terms)))
    hits = {}
    errors = []

    def path_fails(exc):
        errors.append(str(exc))

    for root in ROOTS:
        if not root.is_mount():
            errors.append(str(root) + " 未挂载")
            continue
        for path, dirs, files in os.walk(root, onerror=path_fails):
            dirs[:] = [x for x in dirs if not x.startswith((".", "@", "#"))]
            folder = Path(path)
            parts = folder.relative_to(root).parts
            for name in files:
                f = Path(name)
                if f.suffix.lower() not in VIDEO or f.name.startswith("."):
                    continue
                parts_norm = [normalized(p) for p in (*parts, f.stem)]
                if any(k == p or (len(k) >= 2 and k in p) for k in keys for p in parts_norm):
                    item = str(root / (parts[0] if parts else name))
                    hits[item] = hits.get(item, 0) + 1
    return {
        "candidates": [{"path": p, "video_files": n} for p, n in sorted(hits.items())],
        "errors": errors,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("title")
    parser.add_argument("--alias", action="append", default=[])
    args = parser.parse_args()
    terms = list(dict.fromkeys(t.strip() for t in [args.title, *args.alias] if normalized(t)))
    if not terms:
        parser.error("请输入片名")
    cloud = catalog(terms)
    local_terms = list(terms)
    # An exact catalog title can supply the Japanese name used on disk.
    exact = {normalized(t) for t in terms}
    for row in cloud["candidates"]:
        if any(normalized(row.get(k) or "") in exact for k in ("name", "original_name")):
            local_terms.extend(t for t in (row.get("name"), row.get("original_name")) if t)
    print(json.dumps({"local": local(local_terms), "quark": cloud}, ensure_ascii=False))


if __name__ == "__main__":
    main()

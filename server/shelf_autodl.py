"""Restricted web adapter for the existing quark_ctl.py autodl entry point."""

import os, re, sys, json, subprocess, shutil, fcntl, time
from pathlib import Path
from shelf_jobs import *
from shelf_companions import film_alias


def result(state):
    print("SHELF_RESULT=" + state, flush=True)


def film_choice(x, d, qscore=None, *, all_versions=False):
    """Enumerate identifiable encodes, never every file in a mixed film directory."""
    from shelf_quality import annotate

    empty = [] if all_versions else None
    if x.get("segment") or x.get("auditOnly") or not d.get("scan_complete") or d.get("error"):
        return empty
    keys = {s for s in x["names"] if len(s) >= 3}
    keys |= {s[:-3] + "arc" for s in keys if s.isascii() and s.endswith("hen") and len(s) > 7}
    keys |= {s[3:] for s in keys if s.startswith(("劇場版", "剧场版")) and len(s) >= 7}
    extra = re.compile(
        r"花絮|特典|预告|菜单|采访|映像特典|S\d{1,2}E\d+|"
        r"(?<![a-z])(?:SP|Extra|Menu|MV|PV|CM|NCOP|NCED|Bonus|Preview|Sample|Trailer)s?(?![a-z])",
        re.I,
    )
    # Compare complete names before the release tags. A common title prefix is not a
    # movie identity, and 1920x804 describes a cropped video, not the release year.
    markers = re.compile(
        r"(?<![a-z0-9])(?:\d{3,5}\s*[x×*]\s*\d{3,5}|(?:4320|2160|1440|1080|720|480)[pi]?|"
        r"[48]k|u?hd|fhd|full[ ._-]*hd|bd(?:rip|mv)?|blu[ ._-]*ray|remux|web[ ._-]*(?:dl|rip)|"
        r"dovi|dv|hdr(?:10\+?)?|x26[45]|h[ ._-]?26[45]|hevc|avc|av1|chs|cht|(?:19|20)\d{2})(?![a-z0-9])"
        r"|简中|简体|简日|繁中|内封|内嵌|双语|双音轨|蓝光",
        re.I,
    )

    def title(text):
        return norm(markers.split(text, 1)[0])

    def recognized(text):
        return any(text.endswith(key) for key in keys)

    found = []
    total = 0
    for folder in d["folders"]:
        path = folder.get("path", "")
        if extra.search(path) or not re.fullmatch("[a-zA-Z0-9_-]+", str(folder.get("fid", ""))):
            continue
        leaf = title(path.rsplit("/", 1)[-1])
        valid = [
            v
            for v in folder["files"]
            if v.get("kind") == "video"
            and v.get("size", 0) >= 10_000_000
            and re.fullmatch("[a-zA-Z0-9_-]+", str(v.get("fid", "")))
            and re.search(r"\.(?:mkv|mp4|avi|mov|m4v|ts)\Z", v["name"], re.I)
            and not extra.search(v["name"])
        ]
        total += len(valid)
        for v in valid:
            stem = Path(v["name"]).stem
            clean = title(stem)
            years = set(
                re.findall(r"(?<![\dx×*])((?:19|20)\d\d)(?!\d|p|[ ._-]*[x×*]\d)", stem, re.I)
            )
            if years and x.get("year") and str(x["year"]) not in years:
                continue
            # A sibling Film 2 / Film: Another Story must not qualify via its parent.
            direct = recognized(clean) or film_alias(x, v["name"])
            if not direct and any(key in clean for key in keys):
                continue
            named = recognized(leaf) and (not clean or len(valid) == 1)
            if len(valid) > 1 and not direct and not named:
                continue
            found.append((direct or named, folder, v))
    picks = [(folder, v) for ok, folder, v in found if ok]
    if not picks and total == 1 and len(found) == 1 and len(d["folders"]) == 1:
        _, folder, v = found[0]
        if not re.search(r"合集|全集|Season|第.+季", folder["path"], re.I):
            picks = [(folder, v)]
    if all_versions:
        return picks
    if not picks:
        return None

    def rank(pair):
        folder, v = pair
        item = annotate(dict(v, folderPath=folder["path"]), minutes=x.get("dur"))
        if qscore:
            return item["rank"][:2] + (qscore(folder["path"] + " " + v["name"]),) + item["rank"][2:]
        return item["rank"]

    return max(picks, key=rank)


def run(ctl, a):
    from shelf_pipeline import execute

    try:
        flags = ctl.parse_flags(a)
        mode = flags.get("shelf-mode")
        if mode in ("preview", "speed"):
            code = execute(ctl, a, film_choice)
        else:
            with (PR / "quark.lock").open("a") as lock:
                if mode == "episode":
                    k = int(flags["shelf-id"])
                    ep = int(flags["shelf-ep"])
                    if not (0 < k <= 999999999 and 1 <= ep <= 3000):
                        raise ValueError("invalid episode")
                    fcntl.flock(lock, fcntl.LOCK_SH)
                    with (PR / ("anime-%d-e%d.lock" % (k, ep))).open("a") as guard:
                        fcntl.flock(guard, fcntl.LOCK_EX)
                        code = execute(ctl, a, film_choice)
                else:
                    fcntl.flock(lock, fcntl.LOCK_EX)
                    code = execute(ctl, a, film_choice)
    except (ValueError, KeyError):
        code = "ambiguous"
    except (Exception, SystemExit):
        code = "failed"
    result(code)

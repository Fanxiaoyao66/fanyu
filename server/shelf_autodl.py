"""Restricted web adapter for the existing quark_ctl.py autodl entry point."""

import os, re, sys, json, subprocess, shutil, fcntl, time
from pathlib import Path
from shelf_jobs import *


def result(state):
    print("SHELF_RESULT=" + state, flush=True)


def film_choice(x, d, qscore=lambda b: 0):
    if not d.get("scan_complete") or d.get("error"):
        return None
    picks = []
    keys = {s for s in x["names"] if len(s) >= 3}
    keys |= {s[:-3] + "arc" for s in keys if s.isascii() and s.endswith("hen") and len(s) > 7}
    keys |= {s[3:] for s in keys if s.startswith(("劇場版", "剧场版")) and len(s) >= 7}
    for group in d["folders"]:
        loc = group.get("path", "")
        if re.search(
            r"花絮|特典|预告|菜单|采访|音轨|(?:^|/)(?:SP|Extra|Menu|PV|CM|NCOP|NCED|Bonus|MV|Trailer)s?(?:/|$)",
            loc,
            re.I,
        ):
            continue
        valid = [
            v
            for v in group["files"]
            if v["kind"] == "video"
            and not re.search(
                r"\[(?:SP|Menu|CM|PV|NC(?:ED|OP)|Preview)|预告|花絮|特典|映像特典|S\d{1,2}E\d+",
                v["name"],
                re.I,
            )
        ]
        if len(valid) != 1:
            continue
        v = valid[0]
        if not re.fullmatch("[a-zA-Z0-9_-]+", str(group.get("fid", ""))) or v.get("size", 0) < 10000000:
            continue
        if not re.search(r"\.(mkv|mp4|avi|mov|m4v|ts)$", v["name"], re.I):
            continue
        direct = norm(Path(v["name"]).stem)
        folder = norm(loc.split("/")[-1])
        if re.search(r"[\[\s(](?:MV|CM|PV|Trailer|SP|Menu|NCOP|NCED|Preview)[\]\s).]", v["name"], re.I):
            continue
        exact = any(a in direct for a in keys)
        named = any(a in folder for a in keys)
        picks.append((exact, named, group, v))
    if not picks:
        return None
    if len(picks) == 1:
        return (
            picks[0][2:]
            if (
                picks[0][0]
                or picks[0][1]
                or (
                    len(d["folders"]) == 1
                    and not re.search(r"合集|全集|Season|第.+季", picks[0][2]["path"], re.I)
                )
            )
            else None
        )
    verified = [q for q in picks if q[0] or q[1]]
    if len(verified) == 1:
        return verified[0][2:]
    if not verified:
        return None

    def rank(q):
        blob = (q[2]["path"] + " " + q[3]["name"]).lower()
        return (qscore(blob), bool(re.search("简|chs|scjp", blob)), q[3]["size"])

    # Rank recognized encodes of this film only. Multiple film years or unrelated
    # installments sharing the same prefix must be reviewed before transfer.
    for q in verified:
        title = q[3]["name"]
        years = set(re.findall(r"(?<!\d)((?:19|20)\d\d)(?!\d|p|x)", title, re.I))
        if years and x.get("year") and x["year"] not in years:
            return None
        if any(re.search(re.escape(a) + r"(?:part|movie|第)?[2-9](?!\d)", norm(title)) for a in keys):
            return None
    return max(verified, key=rank)[2:]


def run(ctl, a):
    from shelf_pipeline import execute

    try:
        flags = ctl.parse_flags(a)
        mode = flags.get("shelf-mode")
        if mode == "preview":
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

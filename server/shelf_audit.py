"""Private reviewed files. No provider requests or media tasks in this module."""

from collections import defaultdict, Counter
from copy import deepcopy
import hashlib
import json
import re

import shelf_match as match
from shelf_links import ref


def load():
    p = match.PR / "audit-v1.json"
    if not p.exists():
        return {}
    obj = match.read(p)
    if obj.get("version") != 1 or not isinstance(obj.get("files"), dict):
        raise ValueError("文件核对记录不可用")
    return obj


def uid(f):
    from shelf_manual import digest, file_key

    return digest(file_key(f))


def undecorate(page):
    """Allow repeated projection on a weekly delta or a manual change."""
    items = []
    for x in page["items"]:
        meta = x.pop("audit", None)
        if meta and meta["kind"] == "new":
            continue
        if meta:
            for k in ("coverage", "shareCount", "infoOnly", "auditOnly"):
                x.pop(k, None)
            x.pop("releaseFormat", None)
            x.update(meta.get("base", {}))
        if x.pop("auditSeries", False):
            x.pop("seriesKey", None)
        items.append(x)
    page["items"] = items
    page.get("discovery", {}).pop("audit", None)


def correct(page, db):
    for x in page["items"]:
        patch = db.get("fixes", {}).get(str(x["id"]))
        if not patch or x.get("manualConfirmed"):
            continue
        if x["ids"][0] == patch["old"] and x["j"] == patch["j"]:
            x.update(deepcopy(patch["fields"]))
        if x["ids"][0] == patch["al"]:
            x["identityFixed"] = True


def materialize(index, db, inv, records):
    """Recheck local evidence, prefer manual claims and coalesce newly catalogued IDs."""
    from shelf_manual import claims, file_key

    taken = claims(records)
    aliases = defaultdict(list)
    for k, x in index.items():
        if x.get("ids") and x["ids"][0] and not x.get("manualConfirmed"):
            aliases[str(x["ids"][0])].append(k)
    valid = defaultdict(list)
    grouped = {}
    for k, row in db["works"].items():
        al = str(row["item"]["ids"][0])
        options = aliases.get(al, [])
        if len(options) > 1:
            continue
        dest = options[0] if options else k
        if dest in index and str(index[dest]["ids"][0]) != al:
            continue
        grouped[k] = dest
    for key, f in db["files"].items():
        if f["status"] not in ("match", "known") or file_key(f) in taken:
            continue
        target = f["target"]
        k = grouped.get(target) if f["status"] == "match" else target
        x = index.get(k) or (
            db["works"][target]["item"] if k and target in db["works"] else None
        )
        if not x or x.get("manualConfirmed") or x["ids"][0] != f["al"]:
            continue
        if x.get("ep") and f["episode"] > x["ep"]:
            continue
        if uid(f) == key and not inv.reason(f):
            valid[k].append(f)
    return valid


def project(page, a, review, records, inv, db=None):
    """Only public, aggregate fields go to the catalog. Keep unresolved files actionable."""
    import shelf_manual as sm

    if db is None:
        db = load()
    if not db:
        return review
    correct(page, db)
    idx = {str(x["id"]): x for x in page["items"]}
    inv = inv or sm.Inventory()
    active = materialize(idx, db, inv, records)
    series = defaultdict(list)
    for k, entry in db["works"].items():
        if k in idx or k not in active:
            continue
        x = deepcopy(entry["item"])
        page["items"].append(x)
        idx[k] = x
        owner = idx.get(entry.get("owner"))
        if owner and owner is not x:
            if not owner.get("seriesKey"):
                owner.update(seriesKey="bg/" + str(owner["id"]), auditSeries=True)
            x["seriesKey"] = owner["seriesKey"]
        elif entry.get("group"):
            series[entry["group"]].append(x)
    for group, members in series.items():
        if len(members) > 1:
            for x in members:
                x["seriesKey"] = (
                    "audit/" + hashlib.sha256(group.encode()).hexdigest()[:16]
                )
    done = set()
    totals = Counter()
    for k, files in active.items():
        x = idx[k]
        origin = db["works"].get(k, {}).get("item", {})
        new = bool(origin and x.get("auditOnly") and x["ids"][0] == origin["ids"][0])
        base = {
            n: x[n]
            for n in ("coverage", "shareCount", "infoOnly", "auditOnly")
            if n in x
        }
        eps = sorted({f["episode"] for f in files})
        isolate = db.get("isolated", {}).get(k) == x["ids"][0] and k in db.get(
            "isolated", {}
        )
        if isolate and x["fmt"] == "MOVIE" and (x.get("ep") or 0) > 1:
            base["fmt"] = x["fmt"]
            x.update(fmt="SPECIAL", releaseFormat="MOVIE")
        if x.get("infoOnly") or new or isolate:
            x.pop("infoOnly", None)
            x["auditOnly"] = True
            x["coverage"] = eps
        else:
            x["coverage"] = sorted(set(x.get("coverage", [])) | set(eps))
        codes = {f["code"] for f in files}
        prior = set(a.get("refs", {}).get(k, {}).get("refs", {}))
        x["shareCount"] = max(len(prior | codes), x.get("shareCount", 0))
        x["audit"] = dict(
            kind="new" if new else "supplement",
            count=len(files),
            episodes=eps,
            complete=bool(x.get("ep") and eps == list(range(1, x["ep"] + 1))),
            base=base,
        )
        totals[x["audit"]["kind"]] += 1
        done.update(uid(f) for f in files)
    result = []
    taken = sm.claims(records)
    for row in review:
        case = a.get("reviewEvidence", {}).get(row.get("caseId"), {})
        left = 0
        for f in case.get("files", []):
            key = uid(f)
            if sm.file_key(f) in taken:
                continue
            if case.get("partial") or inv.reason(f):
                totals["unavailable"] += 1
            elif key in done:
                continue
            elif db["files"].get(key, {}).get("status") == "extra":
                totals["extra"] += 1
                continue
            else:
                totals["pending"] += 1
            left += 1
        if left or not case.get("files"):
            row["remainingFiles"] = left
            result.append(row)
    page["discovery"]["audit"] = dict(
        works=totals["new"],
        supplements=totals["supplement"],
        files=len(done),
        extra=totals["extra"],
        pending=totals["pending"],
        unavailable=totals["unavailable"],
        at=db["at"],
    )
    return result


def inspect(files, mapping, index, records, inv, partial):
    db = load()
    if not db:
        return files
    handled = {
        uid(f) for rows in materialize(index, db, inv, records).values() for f in rows
    }
    result = []
    for f in files:
        note = db["files"].get(f["id"], {})
        if (
            not partial
            and f["available"]
            and (f["id"] in handled or note.get("status") == "extra")
        ):
            continue
        if note:
            f.update(
                reviewNote=note.get("reason", ""), suggestedTitle=note.get("title", "")
            )
        result.append(f)
    return result


def private(idx, sources, urls, state, records):
    from shelf_manual import Inventory

    db = load()
    if not db:
        return
    valid = materialize(idx, db, Inventory(urls), records)
    for k, x in idx.items():
        if not x.get("audit"):
            continue
        if x.get("auditOnly"):
            sources[k] = []
            x["proof"] = {}
        elif k in state.get("waiting", {}) or state.get("jobs", {}).get(k, {}).get(
            "auto"
        ):
            continue
        seen = {ref(r["quark"]) for r in sources[k]}
        proofs = {}
        for f in valid.get(k, []):
            code = f["code"]
            if code in urls:
                proofs.setdefault(code, {})[f["fp"]] = f["episode"]
        x["auditProof"] = proofs
        x["auditOnlyCodes"] = sorted(set(proofs) - seen)
        for code in x["auditOnlyCodes"]:
            sources[k].append(dict(quark=urls[code], name=x["n"]))


def reserved():
    """Do not let a future crawler attach an audited fingerprint to another work."""
    return {
        (f["code"], f["fp"])
        for f in load().get("files", {}).values()
        if f.get("status") in ("match", "known")
    }

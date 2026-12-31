"""Produce a public summary and resolve private source references separately."""

from shelf_match import PR, read, share
from shelf_links import ref
from pathlib import Path
import re, collections, time


def overlay():
    p = PR / "series.json"
    return read(p) if p.exists() else {}


def status():
    p = PR.parent / "inventory/status.json"
    try:
        return read(p)
    except (OSError, ValueError):
        return {}


def private(idx, sel, sources, raw):
    a = overlay()
    urls = {
        ref(u): u for e in raw for u in (e["quark"], *e.get("kdocs_alternates", [])) if share(u)
    }
    state = read(PR / "personal.json")
    for links in state.get("extraSources", {}).values():
        for u in links:
            if share(u):
                urls[ref(u)] = u
    import shelf_manual

    manual = {str(row["id"]): row for row in shelf_manual.ledger().values()}
    inventory = shelf_manual.Inventory(urls) if manual else None
    for k, x in idx.items():
        rec = a.get("refs", {}).get(k, {})
        x["proof"] = {}
        if x.get("manualConfirmed"):
            sources[k] = shelf_manual.bind(x, manual.get(k), urls, inventory)
            continue
        if x.get("verifiedExtra"):
            sources[k] = []
            if not rec.get("verifiedExtra") or rec.get("route") != x["ids"][3]:
                continue
        elif x.get("discovered"):
            if k not in a.get("records", {}):
                continue
            sel[k] = a["selected"][k]
        elif (
            not sources[k]
            or k in state.get("waiting", {})
            or state.get("jobs", {}).get(k, {}).get("auto")
        ):
            continue
        seen = {ref(e["quark"]) for e in sources[k]}
        for code, z in sorted(rec.get("refs", {}).items(), key=lambda pair: -len(pair[1]["eps"])):
            if code in seen or code not in urls or not z["files"]:
                continue
            if len(x["proof"]) >= 4:
                break
            sources[k].append(dict(quark=urls[code], name=x["n"]))
            x["proof"][code] = z["files"]


    import shelf_audit
    shelf_audit.private(idx, sources, urls, state, manual)
    import shelf_segments
    shelf_segments.apply(idx, a, manual, inventory, urls=urls, sources=sources)


def public(d, a, sel, added):
    import shelf_manual

    shelf_manual.undecorate(d)
    metrics = d["metrics"].copy()
    items = d["items"]
    metrics.update(
        works=len(items),
        four_ids=sum(all(x["ids"]) for x in items),
        ai_labeled=sum(bool(x["t"]) for x in items),
        complete_scores=sum(all(r[0] and r[1] for r in x["r"]) for x in items),
    )
    d["metrics"] = metrics
    groups = collections.defaultdict(list)
    for x in items:
        k = str(x["id"])
        rec = a.get("refs", {}).get(k, {})
        route = x["ids"][3] or ""
        m = re.fullmatch(r"tv/(\d+)(?:/season/(\d+)(?:/episode/(\d+))?)?", route)
        root = "tv/" + m[1] if m else "bg/" + k
        if k in added:
            x["discovered"] = True
            if rec.get("type") != "TV":
                root = rec.get("root", root)
        if rec.get("verifiedExtra") and rec.get("refs"):
            x.update(verifiedExtra=True, ep=1, parentName=rec["parentName"], fmt=rec["type"])
            x["ids"][3] = rec["route"]
            root = rec["root"]
            m = re.fullmatch(r"tv/(\d+)/season/(0)/episode/(\d+)", rec["route"])
            x.pop("infoOnly", None)
        if rec.get("refs"):
            rows = rec["refs"]
            x["coverage"] = sorted({n for y in rows.values() for n in y["eps"]})
            x["shareCount"] = len(rows)
        sn = 0
        if m and x["fmt"] not in ("MOVIE", "OVA", "SPECIAL", "MUSIC"):
            sn = int(m[2] or 1)
            if sn == 1:
                sn = sel.get(k, {}).get("sn") or 1
            if k == "472741":
                sn = 3
        first = int(m[3] or 1) if m else 1
        if (
            not x.get("verifiedExtra")
            and x.get("discovered")
            and (rec.get("type") in ("OVA", "SPECIAL") or rec.get("segment"))
        ):
            x["infoOnly"] = True
        x["partStart"] = first
        x["seasonNo"] = sn
        groups[root].append(x)
    for g, rows in groups.items():
        if len(rows) < 2:
            continue
        for x in rows:
            x["seriesKey"] = g
    d["discovery"] = dict(status=status(), at=a.get("at"))
    return shelf_manual.project(d, a)

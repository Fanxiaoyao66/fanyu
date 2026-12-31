"""A private, user-owned overlay. The crawler can refresh evidence, never decisions."""

from collections import Counter
from contextlib import contextmanager
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
import time
import unicodedata

import shelf_match as match
from shelf_links import ref
from shelf_wait import Reject

KINDS = {"TV": "第 {} 季", "OVA": "OVA", "SPECIAL": "特别篇", "MOVIE": "剧场版"}
VIDEO = re.compile(r"\.(mkv|mp4|avi|mov|m4v|ts|exe|zip|7z|rar)$", re.I)


def packed(obj):
    return (
        json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        .replace("<", "\\u003c")
        .encode()
    )


def digest(value):
    return hashlib.sha256(packed(value)).hexdigest()[:24]


def ledger():
    p = match.PR / "manual-review.json"
    if not p.exists():
        return {}
    obj = match.read(p)
    if obj.get("version") != 1 or not isinstance(obj.get("decisions"), dict):
        raise Reject("手动确认记录格式异常，已停止写入")
    return obj["decisions"]


def file_key(f):
    return (f["code"], f["fp"])


def claims(records):
    return {file_key(f) for row in records.values() for f in row["files"]}


def links():
    rows = match.read(match.DATA / "anime_catalog_enriched.json")
    extra = match.read(match.PR / "personal.json").get("extraSources", {})
    return {
        ref(u)
        for group in (((e["quark"], *e.get("kdocs_alternates", [])) for e in rows), extra.values())
        for urls in group
        for u in urls
        if match.share(u)
    }


class Inventory:
    """Revalidate exact paths and sizes against the last complete scan, without network I/O."""

    def __init__(self, known=None):
        self.home = match.PR.parent / "inventory"
        p = self.home / "inactive.json"
        self.inactive = set(match.read(p)) if p.exists() else set()
        self.known = links() if known is None else known
        self.cache = {}

    def reason(self, f):
        code = f["code"]
        if (
            code not in self.known
            or code in self.inactive
            or not re.fullmatch("[a-f0-9]{16}", code)
        ):
            return "分享失效或已移除"
        if not VIDEO.search(f["name"]) or f["size"] <= 0:
            return "请确认视频或单视频压缩包"
        if code not in self.cache:
            try:
                data = match.read(self.home / (code + ".json"))
            except (ValueError, OSError):
                data = {}
            self.cache[code] = (
                None
                if data.get("partial")
                else {
                    (path, name, size)
                    for path, files in data.get("folders", {}).items()
                    for name, size in files
                }
            )
        current = self.cache[code]
        if current is None:
            return "目录尚未读完"
        key = f["path"], f["name"], f["size"]
        if key not in current or ref(key[0] + "\0" + key[1] + "\0" + str(key[2])) != f["fp"]:
            return "文件已变动，等待下次巡检"
        return ""


def bind(x, row, urls, inventory):
    x["proof"] = {}
    sources = []
    if row and row["id"] == x["id"]:
        x["manualKey"] = row["decisionId"]
        for f in row["files"]:
            code = f["code"]
            if code in urls and not inventory.reason(f):
                if code not in x["proof"]:
                    sources.append(dict(quark=urls[code], name=x["n"]))
                x["proof"].setdefault(code, {})[f["fp"]] = f["episode"]
    return sources


def show_files(files, inv, taken):
    shares, result, mapping = {}, [], {}
    for f in files:
        uid = digest(file_key(f))
        if uid in mapping:
            continue
        mapping[uid] = f
        reason = "已手动确认" if file_key(f) in taken else inv.reason(f)
        ep = f.get("episode") or 0
        result.append(
            dict(
                id=uid,
                path=f["path"],
                name=f["name"],
                size=f["size"],
                source=shares.setdefault(f["code"], len(shares) + 1),
                episode=ep if type(ep) is int and 1 <= ep <= 999 else 0,
                available=not reason,
                why=reason,
            )
        )
    return result, mapping


def inspect_case(req, index, a, records, inv):
    key = req.get("caseId")
    case = a.get("reviewEvidence", {}).get(key) if isinstance(key, str) else None
    if not case:
        raise Reject("待核对记录已变化，请刷新再试")
    owner = str(case["owner"])
    parent = index.get(owner, {})
    files, mapping = show_files(case["files"], inv, claims(records))
    if case.get("partial"):
        for f in files:
            f.update(available=False, why="本次巡检未读完目录")
    import shelf_audit

    files = shelf_audit.inspect(files, mapping, index, records, inv, case.get("partial"))
    candidates = [
        {k: c.get(k) for k in ("id", "title", "type", "year", "episodes", "basis", "level")}
        for c in case.get("candidates", [])
    ]
    kind = case["type"] if case.get("type") in KINDS else "SPECIAL"
    season = min(99, max(1, case.get("season") or 1)) if kind == "TV" else 0
    title = (parent["n"] + " " + KINDS[kind].format(season)).strip() if parent else ""
    view = dict(
        caseId=key,
        files=files,
        candidates=candidates,
        title=title,
        type=kind,
        season=season,
        year="",
        owner=owner,
    )
    view["revision"] = digest([view, case.get("candidates", [])])
    return view, mapping, case


def decide(req, index, a, records, inv):
    view, mapping, case = inspect_case(req, index, a, records, inv)
    if req.get("revision") != view["revision"]:
        raise Reject("文件、候选或确认状态已变化，请重新打开核对")
    cid = req.get("candidateId")
    chosen = next((x for x in case.get("candidates", []) if x["id"] == cid), {})
    if cid not in (None, "") and not chosen:
        raise Reject("候选作品已变化，请重新选择")
    title = req.get("title", chosen.get("title", ""))
    title = unicodedata.normalize("NFC", title.strip()) if isinstance(title, str) else ""
    if (
        not 1 <= len(title) <= 120
        or not match.norm(title)
        or re.search(
            r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069<>]|https?://|pan\.quark\.cn", title, re.I
        )
    ):
        raise Reject("请输入有效作品名，限 120 字，请勿填入链接")
    kind = req.get("type", chosen.get("type", view["type"]))
    sn = req.get("season", view["season"] if kind == "TV" else 0)
    if (
        kind not in tuple(KINDS)
        or type(sn) is not int
        or not (1 <= sn <= 99 if kind == "TV" else sn == 0)
    ):
        raise Reject("请检查作品类型及季号")
    year = str(req.get("year", chosen.get("year")) or "")
    if year and not re.fullmatch(r"(?:19|20)\d\d", year):
        raise Reject("请填写四位年份或留空")
    rows = req.get("files")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 200:
        raise Reject("请勾选 1 至 200 个视频")
    allowed = {f["id"] for f in view["files"] if f["available"]}
    selected, episodes = [], set()
    for r in rows:
        if not isinstance(r, dict) or not isinstance(r.get("id"), str) or r["id"] not in allowed:
            raise Reject("文件不可选、重复或已确认，请重新核对")
        allowed.remove(r["id"])
        ep = r.get("episode")
        if type(ep) is not int or not 1 <= ep <= 999 or ep in episodes:
            raise Reject("集号须为 1 至 999 且不能重复，每集请选择一个版本")
        episodes.add(ep)
        f = mapping[r["id"]]
        selected.append(
            dict(
                code=f["code"],
                fp=f["fp"],
                path=f["path"],
                name=f["name"],
                size=f["size"],
                episode=ep,
            )
        )
    if kind == "MOVIE" and episodes != {1}:
        raise Reject("每部电影只能选择一个视频")
    if not view["owner"] and len({f["code"] for f in selected}) > 1:
        raise Reject("未关联原作时，一次只能选择同一分享下的文件")
    decision = secrets.token_hex(12)
    uid = 900_000_000 + secrets.randbelow(100_000_000)
    while str(uid) in index or any(uid == r["id"] for r in records.values()):
        uid = 900_000_000 + secrets.randbelow(100_000_000)
    return dict(
        decisionId=decision,
        id=uid,
        caseId=view["caseId"],
        owner=view["owner"],
        title=title,
        type=kind,
        season=sn,
        year=year,
        candidate=chosen,
        at=int(time.time()),
        files=sorted(selected, key=lambda f: f["episode"]),
    )


def listing(records, inv):
    items = []
    for row in reversed(list(records.values())):
        files = show_files(row["files"], inv, set())[0]
        items.append(
            dict(
                **{
                    k: row[k]
                    for k in ("decisionId", "id", "title", "type", "season", "owner", "at")
                },
                available=all(f["available"] for f in files),
                count=len(files),
                files=files,
            )
        )
    return {"items": items}


def undecorate(page):
    """Remove the previous projection before a weekly merge or an immediate republish."""
    import shelf_audit

    page["items"] = [x for x in page["items"] if not x.get("manualConfirmed")]
    shelf_audit.undecorate(page)
    for x in page["items"]:
        if x.pop("manualSeries", False):
            x.pop("seriesKey", None)


def work(row, parent, inv):
    c = row["candidate"]
    eps = [f["episode"] for f in row["files"]]
    live = [f for f in row["files"] if not inv.reason(f)]
    source = "手动确认"
    title = parent.get("n", "")
    item = dict(
        id=row["id"],
        n=row["title"],
        j="",
        alt=[],
        year=row["year"],
        date="",
        g=[],
        s=None,
        c=0,
        t={},
        ids=[c.get("al"), c.get("mal"), c.get("bg"), c.get("route") or None],
        r=[[None, None, None, None] for _ in range(4)],
        read=dict(s=0, c=0, r=0),
        conf=1,
        poster=parent.get("poster", ""),
        intro="",
        source=source,
        cast=[],
        fmt=row["type"],
        ep=max(eps),
        dur=None,
        studio=[],
        st="FINISHED",
        lvl=parent.get("lvl", 0),
        flags=[],
        mask=parent.get("mask", False),
        wt=0,
        disputed=False,
        partStart=1,
        seasonNo=row["season"],
        manualConfirmed=True,
        manualEpisodes=eps,
        discovered=True,
        parentName=title,
        coverage=sorted(f["episode"] for f in live),
        shareCount=len({f["code"] for f in live}),
    )
    if not live:
        item.update(manualUnavailable=True, infoOnly=True)
    if title:
        if not parent.get("seriesKey"):
            parent.update(seriesKey="bg/" + row["owner"], manualSeries=True)
        item["seriesKey"] = parent["seriesKey"]
    return item


def project(page, a, records=None, inv=None, audit_db=None):
    from shelf_review import public

    if records is None:
        records = ledger()
    undecorate(page)
    disc = page["discovery"]
    import shelf_audit

    review, stats = public(a)
    original = len(review)
    review = shelf_audit.project(page, a, review, records, inv, audit_db)
    if "audit" in disc:
        stats["auditResolved"] = original - len(review)
        stats["aiSuggested"] = sum(bool(r.get("suggestions")) for r in review)
    index = {str(x["id"]): x for x in page["items"]}
    if records:
        taken = claims(records)

        def handled(row):
            files = a.get("reviewEvidence", {}).get(row.get("caseId"), {}).get("files", [])
            return bool(files) and all(file_key(f) in taken for f in files)

        remaining = [r for r in review if not handled(r)]
        stats["manualResolved"] = len(review) - len(remaining)
        stats["aiSuggested"] = sum(bool(r.get("suggestions")) for r in remaining)
        review = remaining
        inv = inv or Inventory()
        for r in records.values():
            if str(r["id"]) in index:
                raise Reject("手动作品编号冲突，请检查目录")
            page["items"].append(work(r, index.get(r["owner"], {}), inv))
    import shelf_segments
    shelf_segments.apply({str(x["id"]):x for x in page["items"]},a,records,inv,audit_db=audit_db)
    counts = Counter(x["seriesKey"] for x in page["items"] if x.get("seriesKey"))
    disc.update(
        review=review,
        reviewStats=stats,
        manualCount=len(records),
        added=sum(bool(x.get("discovered")) for x in page["items"]),
        series=sum(n > 1 for n in counts.values()),
    )
    page["metrics"]["works"] = len(page["items"])
    if "audit" in disc:
        items = page["items"]
        page["metrics"].update(four_ids=sum(all(x["ids"]) for x in items),
            ai_labeled=sum(bool(x.get("t")) for x in items),
            complete_scores=sum(all(r[0] and r[1] for r in x["r"]) for x in items))
    return page


@contextmanager
def exclusive():
    # All production variants run on Linux. Offline Windows tests use the state locks.
    with (match.PR / "build.lock").open("a") as lock:
        if os.name == "posix":
            import fcntl

            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Reject("目录正在更新，稍后即可确认") from None
        yield


def atomic(path, raw):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
            f.close()
            os.chmod(temp, 0o644 if path.parent == match.SITE else 0o600)
            os.replace(temp, path)
        finally:
            f.close()
            temp.unlink(missing_ok=True)


def publish(page, a, records, inv):
    project(page, a, records, inv)
    buf = b"window.SHELF=" + packed(page) + b";"
    files = [
        (match.PR / "manual-review.json", packed(dict(version=1, decisions=records))),
        (match.SITE / "catalog.js.gz", gzip.compress(buf, compresslevel=5, mtime=0)),
        (match.SITE / "catalog.js", buf),
    ]
    old = []
    try:
        for path, raw in files:
            prior = path.read_bytes() if path.exists() else None
            atomic(path, raw)
            old.append((path, prior))
        return match.catalog()
    except Exception:
        for path, raw in reversed(old):
            if raw is None:
                path.unlink(missing_ok=True)
            else:
                atomic(path, raw)
        raise


def action(state, req):
    """Called only after the personal API has authenticated the request."""
    from shelf_index import overlay

    act = req["action"]
    if act == "manualReview":
        return inspect_case(req, state.idx, overlay(), ledger(), Inventory())[0]
    if act == "manualList":
        return listing(ledger(), Inventory())
    if act not in ("manualConfirm", "manualUndo"):
        raise Reject("不支持此操作")
    with state.scanlock, state.mutex, exclusive():
        records, inv, a = ledger(), Inventory(), overlay()
        page = json.loads((match.SITE / "catalog.js").read_bytes().split(b"=", 1)[1][:-1])
        if act == "manualConfirm":
            index = {str(x["id"]): x for x in page["items"]}
            row = decide(req, index, a, records, inv)
            records[row["decisionId"]] = row
            message = "已手动收录，可在作品详情中下载"
        else:
            key = req.get("decisionId")
            if not isinstance(key, str) or key not in records:
                raise Reject("这条记录已经撤销，请刷新")
            row = records.pop(key)
            job = state.current.get("jobs", {}).get(str(row["id"]), {})
            if job.get("stage") in ("running", "queued", "checking") or any(
                p.get("stage") in ("queued", "running") for p in job.get("parts", {}).values()
            ):
                raise Reject("下载正在进行，请等待结束后再撤销")
            message = "已撤销手动收录，已下载的文件会保留"
        state.idx = publish(page, a, records, inv)
        state.stamp = 0
        state.previews.clear()
        state.pending.set()
        return dict(message=message, id=row["id"])

"""Private catalog ledger. Web clients only get allowlisted fields and opaque source references."""

import datetime as dt
import gzip
import hashlib
import json
import re
import sqlite3
import time
from contextlib import contextmanager

from shelf_match import PR, DATA, read
from shelf_wait import Reject

ROOT = PR / "kdocs-weekly"
DB = ROOT / "history.sqlite3"
CAT = DATA / "anime_catalog_enriched.json"
OVER = DATA / "anime_metadata_v4.json"
ZONE = dt.timezone(dt.timedelta(hours=8))
BUCKETS = ("added", "sources", "expired", "review", "undo")
TAGS = {
    "shared folder, confirm subdirectories": "共用链接，需确认分季目录",
    "previously rejected": "此前核对已失效，暂不采用",
    "ambiguous catalog title": "同名作品需区分",
    "existing title not mapped": "原条目尚未匹配",
    "uncertain title or season": "片名或季度不明确",
    "multiple source records": "存在多个对应条目",
    "movie and TV conflict": "电影与剧集标记冲突",
    "incomplete cross-platform identity": "平台编号不完整",
}
PHASES = {
    "start": "准备任务",
    "fetch": "读取金山文档",
    "match": "匹配作品编号",
    "merge": "核对片单和作品资料",
    "build": "发布番屿网页",
    "rollback": "还原片单和片源",
    "done": "已完成",
}


def now():
    return int(time.time())


def calendar(ts):
    d = dt.datetime.fromtimestamp(ts, ZONE)
    return (d.date() - dt.timedelta(days=d.weekday())).isoformat()


def next_run(ts=None):
    t = dt.datetime.fromtimestamp(ts if ts is not None else now(), ZONE)
    d = dt.datetime.combine(dt.date.fromisoformat(calendar(t.timestamp())), dt.time(3, 30), ZONE)
    return int((d if d > t else d + dt.timedelta(days=7)).timestamp())


def dump(x):
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"))


def pack(x):
    return gzip.compress(dump(x).encode(), compresslevel=4, mtime=0)


def unpack(b):
    return json.loads(gzip.decompress(b))


def schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS runs(
      id INTEGER PRIMARY KEY AUTOINCREMENT, started INTEGER NOT NULL, ended INTEGER,
      week TEXT NOT NULL, kind TEXT NOT NULL, phase TEXT NOT NULL DEFAULT 'start',
      status TEXT NOT NULL DEFAULT 'running', message TEXT DEFAULT '',
      pairs INTEGER, shares INTEGER, before_n INTEGER, after_n INTEGER,
      origin INTEGER, restored INTEGER, recovered INTEGER NOT NULL DEFAULT 0,
      detail BLOB, delta BLOB, snapshot BLOB);
    CREATE INDEX IF NOT EXISTS by_week ON runs(week,id);
    CREATE INDEX IF NOT EXISTS pending ON runs(status);
    """)


@contextmanager
def connect(init=False):
    db = sqlite3.connect(DB, timeout=3)
    db.row_factory = sqlite3.Row
    try:
        if init:
            schema(db)
        with db:
            yield db
    finally:
        db.close()


def begin(db, kind, target=None, ts=None, recovered=0):
    ts = ts or now()
    return db.execute(
        "insert into runs(started,week,kind,origin,recovered) values(?,?,?,?,?)",
        (ts, calendar(ts), kind, target, recovered),
    ).lastrowid


def safe(s):
    s = re.sub(
        r"(?i)https?://\S+|pan\.quark\S*|(?:密码|提取码|口令|cookie|token|解压码)\s*[:：]?.*",
        "",
        str(s),
    )
    return re.sub(r"[\x00-\x1f\x7f]", "", s).strip()[:180]


def ref(u):
    return hashlib.sha256(u.encode()).hexdigest()[:16]


def fp(row):
    return hashlib.sha256((row["name"] + "\0" + row["quark"]).encode()).hexdigest()


def make_diff(old, new, overlay, visible, review, expired):
    items = {k: [] for k in BUCKETS}
    old_by = {fp(row): row for row in old}
    after = {fp(row): row for row in new}
    changes = []
    names = {}

    def add(kind, key, title, note, link=""):
        items[kind].append(
            dict(id=key, title=safe(title), note=safe(note), ref=ref(link)[:8] if link else "")
        )

    for ident, row in after.items():
        prior = old_by.get(ident)
        meta = overlay["records"].get(ident, {})
        key = meta.get("bangumi_id")
        title = meta.get("canonical_name") or row["name"]
        names[row["name"]] = key
        if prior != row:
            changes.append([prior, row])
            if prior is None:
                source = key in visible
                add(
                    "sources" if source else "added",
                    key,
                    title,
                    "已有作品补录片源" if source else "新收录",
                    row["quark"],
                )
                visible.add(key)
            for u in row.get("kdocs_alternates", []):
                if u not in (prior or {}).get("kdocs_alternates", []):
                    add("sources", key, title, "新增备用片源", u)
        links = [row["quark"]] + row.get("kdocs_alternates", [])
        for j, u in enumerate(links):
            if ref(u) in expired:
                add(
                    "expired",
                    key,
                    title,
                    ("备用源" if j else "主片源")
                    + "已失效"
                    + (" · 另有片源" if len(links) > 1 else ""),
                    u,
                )
    for row in review:
        label = TAGS.get(row.get("reason"), "需要人工核对")
        add(
            "review",
            names.get(row["names"][0]) if len(row["names"]) == 1 else None,
            " / ".join(row["names"]),
            label,
            row.get("url", ""),
        )
    if any(k not in after for k in old_by):
        raise ValueError("Unexpected deletion")
    return items, changes


def save_run(db, rid, items, changes, summary, snapshot=None):
    db.execute(
        """update runs set detail=?,delta=?,pairs=?,shares=?,before_n=?,after_n=?,snapshot=?,phase='build'
        where id=? and status='running'""",
        (
            pack(items),
            pack(changes) if changes else None,
            summary.get("pairs"),
            summary.get("shares"),
            summary["before"],
            summary["after"],
            pack(snapshot) if snapshot else None,
            rid,
        ),
    )


def finish(db, rid, status="ok", message="", end=None):
    row = db.execute("select * from runs where id=? and status='running'", (rid,)).fetchone()
    if not row:
        return
    if status == "ok" and row["detail"] is None:
        raise RuntimeError("Missing run data")
    if row["origin"] and row["detail"] is not None and status == "ok":
        db.execute("update runs set restored=? where id=?", (rid, row["origin"]))
    db.execute(
        "update runs set ended=?,status=?,phase=?,message=? where id=?",
        (end or now(), status, "done" if status == "ok" else row["phase"], safe(message), rid),
    )


def pending(db):
    run = db.execute(
        "select id,phase,kind from runs where status='running' order by id desc limit 1"
    ).fetchone()
    return dict(id=run["id"], text=PHASES[run["phase"]], kind=run["kind"]) if run else None


def eligible(db, rid):
    row = db.execute("select * from runs where id=?", (rid,)).fetchone()
    if (
        not row
        or row["status"] != "ok"
        or row["delta"] is None
        or row["kind"] == "rollback"
        or row["restored"]
    ):
        raise Reject("该批次没有可撤回的变更")
    return row


def blocked():
    current = read(PR / "personal.json")
    return any(j.get("stage") in ("queued", "running") for j in current.get("jobs", {}).values())


def get_history(db, req):
    weeks = [r[0] for r in db.execute("select distinct week from runs order by week desc")]
    today = calendar(now())
    if today not in weeks:
        weeks.insert(0, today)
    week = req.get("week") or weeks[0]
    if week not in weeks:
        raise Reject("未知周次")
    group = req.get("group", "added")
    page = req.get("page", 1)
    rid = req.get("run", 0)
    if group not in BUCKETS or type(page) != int or not 1 <= page <= 5000 or type(rid) != int:
        raise Reject("查询参数无效")
    aggregate = {k: {} for k in BUCKETS}
    selected = None
    runs = []
    have_status = False
    for r in db.execute(
        """select id,kind,started,ended,status,phase,message,pairs,shares,before_n,after_n,
              origin,restored,recovered,detail,(delta is not null) as changed from runs where week=? order by id desc""",
        (week,),
    ):
        row = dict(r)
        details = unpack(row.pop("detail")) if r["detail"] is not None else {k: [] for k in BUCKETS}
        row["changed"] = bool(
            row["changed"] and row["status"] == "ok" and row["kind"] != "rollback"
        )
        row["counts"] = {k: len(v) for k, v in details.items()}
        row["phase"] = PHASES[row["phase"]]
        runs.append(row)
        if rid == r["id"]:
            selected = details
        if r["status"] != "ok" or r["restored"]:
            continue
        # Expiry and review are snapshots, not incremental events.
        snapshot = r["status"] == "ok" and r["kind"] != "rollback"
        for key, entries in details.items():
            if key in ("review", "expired") and (have_status or not snapshot):
                continue
            for item in entries:
                identity = (item["id"] or item["title"], "" if key == "added" else item["ref"])
                aggregate[key].setdefault(identity, item)
        have_status = have_status or snapshot
    if rid and selected is None:
        raise Reject("未找到该批次")
    if not rid:
        selected = {k: list(v.values()) for k, v in aggregate.items()}
    counts = {k: len(v) for k, v in selected.items()}
    latest = db.execute(
        "select ended from runs where status='ok' and kind!='rollback' order by id desc limit 1"
    ).fetchone()
    return dict(
        week=week,
        today=today,
        weeks=weeks,
        selected=rid,
        runs=runs,
        counts=counts,
        group=group,
        page=page,
        pages=max(1, (counts[group] + 23) // 24),
        items=selected[group][(page - 1) * 24 : page * 24],
        busy=pending(db),
        next=next_run(),
        last=latest[0] if latest else None,
    )

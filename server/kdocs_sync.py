"""Weekly KDocs import for the managed server's single maintenance writer."""

import copy
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing

import kdocs_catalog as catalog
import shelf_history as h
from kdocs_merge import TitleIndex, merge, validate
from settings import APP, DATA, PR, STORE
from shelf_match import read
from shelf_wait import Reject

INDEX_URL = "https://raw.githubusercontent.com/bangumi-data/bangumi-data/master/dist/data.json"


def scheduled_at(db, now):
    """One catch-up for the latest slot. Retry twice, even across a restart."""
    following = h.next_run(now)
    rows = db.execute(
        "select status,ended from runs where kind='weekly' and started>=? order by id desc limit 3",
        (following - 7 * 86400,),
    ).fetchall()
    if not rows:
        return now
    if len(rows) == 3 or any(r["status"] != "failed" for r in rows):
        return following
    return min(following, rows[0]["ended"] + (3600 if len(rows) == 1 else 21600))


def history(req, enabled):
    with h.connect() as db:
        view = h.get_history(db, req)
        view["enabled"] = enabled
        view["next"] = scheduled_at(db, h.now()) if enabled else None
        return view


def start(kind, target=None):
    with h.connect() as db:
        if h.pending(db) or catalog.PUBLISHING.exists():
            raise Reject("已有同步任务或未完成的发布，请稍后再试")
        if kind == "rollback":
            if type(target) != int:
                raise Reject("请指定回滚批次")
            h.eligible(db, target)
            if h.blocked():
                raise Reject("请在下载结束后再回滚")
        return h.begin(db, kind, target)


def fetch():
    # No account environment, persistent browser profile, Quark client or mounted browser socket.
    with tempfile.TemporaryDirectory() as home:
        env = {
            name: os.environ[name]
            for name in ("PATH", "SystemRoot", "WINDIR", "LANG", "FANYU_KDOCS_BROWSER")
            if name in os.environ
        }
        env.update(HOME=home, TMPDIR=home, TEMP=home, TMP=home)
        proc = subprocess.run(
            [sys.executable, "-I", "-X", "utf8", str(APP / "kdocs_reader.py")],
            cwd=home,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=210,
            check=True,
        )
        if len(proc.stdout) > 12 * 1024**2:
            raise ValueError("table too large")
        return json.loads(proc.stdout)


def identities():
    cached = h.ROOT / "titles.json"
    try:
        import requests

        with requests.get(
            INDEX_URL, stream=True, timeout=(8, 25), allow_redirects=False
        ) as response:
            response.raise_for_status()
            data = bytearray()
            for chunk in response.iter_content(131072):
                data.extend(chunk)
                if len(data) > 32 * 1024**2:
                    raise ValueError("oversized index")
        index = TitleIndex(json.loads(data))
        if len(index.works) < 7000:
            raise ValueError("incomplete index")
        catalog.put(cached, data)
        return index
    except Exception:
        for path in (cached, DATA / "anime-meta/bgmdata.json"):
            if path.exists():
                return TitleIndex(read(path))
        raise Reject("作品编号索引暂时不可用，请检查 GitHub 连接后重试")


def expired():
    path = STORE / "inventory/crawl.db"
    if not path.is_file():
        return set()
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            return {
                key for (key,) in db.execute("select k from links where live and state='expired'")
            }
    except sqlite3.Error:
        return set()


def enrich(ids):
    """Batch public identifiers only. Never send document rows or share links."""
    query = """query($ids:[Int]) {
      Page(perPage:40) { media(type:ANIME, id_in:$ids) {
        id coverImage { large } isAdult genres status episodes duration
      } }
    }"""
    details = {}
    for i in range(0, len(ids), 40):
        try:
            import requests

            result = requests.post(
                "https://graphql.anilist.co",
                json={"query": query, "variables": {"ids": ids[i : i + 40]}},
                timeout=(5, 10),
                allow_redirects=False,
            )
            result.raise_for_status()
            for media in result.json()["data"]["Page"]["media"]:
                if media.get("id") in ids:
                    details[media["id"]] = media
        except Exception:
            break
    return details


def previous(db):
    row = db.execute(
        "select snapshot from runs where status='ok' and kind!='rollback' and snapshot is not null order by id desc limit 1"
    ).fetchone()
    return h.unpack(row[0]) if row else None


def execute(state, rid, kind, target, stage):
    def phase(key):
        stage(h.PHASES[key])
        with h.connect() as db:
            db.execute("update runs set phase=? where id=?", (key, rid))

    failure = "未能读取金山文档，请检查网络或文档访问权限"
    try:
        data = None
        if kind != "rollback":
            phase("fetch")
            data = fetch()
            failure = "文档结构或条目数量异常，已保留原片库"
            with h.connect() as db:
                db.execute("update runs set snapshot=? where id=?", (h.pack(data), rid))
                rows = validate(data, previous(db))

        phase("rollback" if kind == "rollback" else "merge")
        failure = "片库比对失败，已保留原目录"
        old = read(h.CAT)
        meta = read(h.OVER)
        page = catalog.load_page()
        visible = {v["id"] for v in page["items"]}
        summary = dict(before=len(old))
        if kind == "rollback":
            failure = "条目已被修改或正在追更，无法安全回滚"
            with h.connect() as db:
                prior = h.unpack(h.eligible(db, target)["delta"])
            new, _, items = catalog.reverse(
                copy.deepcopy(old), prior, read(PR / "personal.json"), meta
            )
            delta = []
        else:
            new = copy.deepcopy(old)
            unavailable = expired()

            def resolve():
                phase("match")
                return identities()

            changes = merge(new, meta["records"], rows, resolve, unavailable)
            summary.update(pairs=len(rows), shares=len({u for _, u in rows}))

        details = enrich([row["al_id"] for row in new[len(old) :]])
        phase("build")
        failure = "更新目录失败，请检查可用空间和数据目录权限"
        # Keep the manual overlay current through publication. prepare also assigns
        # identifiers used by make_diff and must run before recording the weekly history.
        with state.scanlock, state.mutex:
            payload = (
                catalog.prepare(old, new, meta, catalog.load_page(), details)
                if old != new
                else None
            )
            if kind != "rollback":
                items, delta = h.make_diff(old, new, meta, visible, changes["review"], unavailable)
            summary["after"] = len(new)
            with h.connect() as db:
                h.save_run(db, rid, items, delta, summary, data)
            if payload:
                if kind == "rollback":
                    if h.blocked():
                        raise Reject("有下载任务，已停止回滚")
                    catalog.reverse(old, prior, state.current, read(h.OVER))
                index = catalog.publish(rid, payload)
                for key in index.keys() - state.idx.keys():
                    state.info["blocked"][key] = "等待媒体库同步"
                state.idx = index
                state.previews.clear()
                state.stamp = 0
                state.pending.set()
            else:
                with h.connect() as db:
                    h.finish(db, rid)
        if kind == "rollback":
            return "已撤回本批次的片单和片源更新"
        return f"新增 {len(items['added'])} 部，片源更新 {len(items['sources'])} 条，待核对 {len(items['review'])} 组"
    except Exception as exc:
        msg = str(exc) if isinstance(exc, Reject) else failure
        with h.connect() as db:
            h.finish(db, rid, "failed", msg)
        raise Reject(msg) from exc

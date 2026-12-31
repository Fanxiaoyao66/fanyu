"""Low-priority inventory. Only share tickets and one page of directory metadata per call."""

import time, os, re, json, fcntl, hashlib, collections, subprocess, sys, sqlite3
from pathlib import Path
from shelf_match import PR, DATA, read, share, CONTAINER
from shelf_links import ident, ref, canonical
from settings import EMBEDDED

HOME = PR.parent / "inventory"
CACHE = PR.parent / "transfer/cache"
DAY = 86400
# Local ceilings, never more than one active call. Slow maintenance once the first pass is finished.
INITIAL = (5, 500, 4000)
MAINTENANCE = (20, 150, 2400)


def limits(db, now):
    fresh = db.execute(
        "select 1 from links where live and stamp=0 and due<=? limit 1", (now,)
    ).fetchone()
    return INITIAL if fresh else MAINTENANCE


# Keep credentials and all cloud capabilities other than folder IDs inside the container.
PAGE = r"""
import sys,json,contextlib,re,os
def page():
 sys.path.insert(0,'/app')
 from quark_auto_save import Quark
 j=json.load(sys.stdin)
 a=Quark(json.load(open(os.environ.get('FANYU_QUARK_CONFIG','/app/config/quark_config.json')))['cookie'][0],0)
 code,pwd,root,_=a.extract_url(j['url'])
 if not code or ('#' in j['url'] and not root):return dict(error='review')
 params=dict(pr='ucpro',fr='pc',pwd_id=code)
 base=a.BASE_URL+'/1/clouddrive/share/sharepage/'
 opt=dict(allow_redirects=False,timeout=(6,15))
 if not j['ticket']:
  r=a._send_request('POST',base+'token',params=dict(pr='ucpro',fr='pc'),json=dict(pwd_id=code,passcode=pwd),**opt)
 else:
  params.update(stoken=j['ticket'],pdir_fid=j['fid'] or root,_page=j['page'],_size=50,_fetch_banner=0,_fetch_share=0,_fetch_total=1,_sort='file_type:asc,updated_at:desc',force=0,ver=2,fetch_share_full_path=0)
  r=a._send_request('GET',base+'detail',params=params,**opt)
 status=r.status_code
 if status==429:return dict(error='rate',delay=int(r.headers.get('Retry-After','0')) if r.headers.get('Retry-After','0').isdigit() else 0)
 if status in (401,403) or 300<=status<400:return dict(error='verify')
 try:d=r.json()
 except ValueError:return dict(error='verify' if status<500 else 'network')
 msg=str(d.get('message',''))+' '+str(d.get('msg',''))
 if re.search('频繁|限流|稍后再试|繁忙|too many|rate limit',msg,re.I) or str(d.get('status'))=='429' or str(d.get('code'))=='429':return dict(error='rate')
 if re.search('验证码|风险|风控|异常访问|登录|登陆|安全验证|人机|访问受限|captcha|forbidden|blocked|unauthori',msg,re.I) or str(d.get('status')) in ('401','403') or str(d.get('code')) in ('401','403'):return dict(error='verify')
 if status!=200 or d.get('code',0)!=0 or d.get('status',200)!=200:
  if re.search('取消分享|分享.*(取消|失效|过期|不存在|被删除|违规)|文件.*(删除|不存在|违规)|分享者.*取消|expired share',msg,re.I):return dict(error='expired')
  if re.search('提取码|密码错误|禁止访问',msg):return dict(error='review')
  return dict(error='network')
 if not j['ticket']:return dict(ticket=d['data']['stoken'])
 rows=d['data']['list']
 total=int(d['metadata']['_total'])
 if total>0 and not rows:return dict(error='empty')
 return dict(more=j['page']*50<total,rows=[[str(i['fid']) if i['dir'] else '',str(i['file_name'])[:512],int(i.get('size') or 0)] for i in rows])
try:
 with contextlib.redirect_stdout(sys.stderr):out=page()
except Exception:out=dict(error='network')
print(json.dumps(out))
"""


def request(url, ticket, fid, page):
    try:
        r = subprocess.run(
            [sys.executable, "-B", "-c", PAGE]
            if EMBEDDED
            else ["docker", "exec", "-i", CONTAINER, "python3", "-B", "-c", PAGE],
            input=json.dumps(dict(url=url, ticket=ticket, fid=fid, page=page)).encode(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=35,
            check=True,
        )
        return json.loads(r.stdout)
    except Exception:
        return dict(error="network")


def dump(v):
    return json.dumps(v, separators=(",", ":"), ensure_ascii=False)


def write(p, x):
    t = p.with_suffix(".part")
    t.write_text(dump(x))
    t.chmod(0o640)
    os.replace(t, p)


def database(path):
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    db.executescript("""
 create table if not exists links(k text primary key,priority int,live int default 1,state text default 'pending',due int default 0,stamp int default 0,tries int default 0,progress text);
 create table if not exists calls(at int);
 create index if not exists by_time on calls(at);
 create table if not exists gate(id int primary key,reason text,until int,errors int);
 insert or ignore into gate values(1,'',0,0);
 """)
    # Old workers stopped all shares on one transport failure. Preserve both the
    # resume cursor and the last published snapshot; try the stalled page after fresh work.
    with db:
        cols = {r["name"] for r in db.execute("pragma table_info(links)")}
        if "restart" not in cols:
            db.execute("alter table links add column restart integer not null default 0")
        if "omitted" not in cols:
            db.execute("alter table links add column omitted integer not null default 0")
        if db.execute("select 1 from gate where reason='network'").fetchone():
            db.execute(
                """update links set due=? where live and state='deferred'
                   and tries>=3 and progress is not null""",
                (int(time.time()),),
            )
            db.execute("update gate set reason='',until=0,errors=0 where reason='network'")
    return db


def sources():
    raw = read(DATA / "anime_catalog_enriched.json")
    extra = read(PR / "personal.json").get("extraSources", {})
    seen = {}
    entries = [u for v in raw for u in (v["quark"], *v.get("kdocs_alternates", []))]
    for u in entries + [u for a in extra.values() for u in a]:
        if not share(u):
            try:
                canonical(u)
            except ValueError:
                continue
        seen.setdefault(ident(u), u)
    return {ref(u): u for u in seen.values()}


def kind(n):
    if re.search(r"\.(mkv|mp4|webm|avi|ts|m4v|mov)$", n, re.I):
        return "video"
    if re.search(r"\.(exe|zip|7z|rar|ddrt\.jpg)$", n, re.I):
        return "archive"


def import_cache(url):
    p = CACHE / (hashlib.sha256(url.encode()).hexdigest() + ".json")
    if not p.exists() or time.time() - p.stat().st_mtime > 7 * DAY:
        return
    d = read(p)
    if not d.get("scan_complete") or d.get("error"):
        return
    return {
        f["path"]: [[v["name"], v.get("size", 0)] for v in f["files"] if kind(v["name"])]
        for f in d["folders"]
    }


def complete(db, k, folders, when, omitted=0):
    dest = HOME / (k + ".json")
    result = dict(stamp=when, folders=folders)
    if omitted:
        # A missing page is not proof of deletion. Only a complete scan replaces
        # the prior inventory; the current listing wins for names we did see.
        if dest.exists():
            for path, rows in read(dest)["folders"].items():
                current = folders.setdefault(path, [])
                names = {n for n, size in current}
                current.extend([n, size] for n, size in rows if n not in names)
        result.update(partial=True, omitted=omitted)
    write(dest, result)
    db.execute(
        """update links set state=?,stamp=?,due=?,progress=null,tries=0,restart=0,omitted=?
           where k=?""",
        ("partial" if omitted else "done", when, when + (DAY if omitted else 30 * DAY), omitted, k),
    )


def seed(db):
    urls = sources()
    raw = read(DATA / "anime_catalog_enriched.json")
    now = int(time.time())
    first = not db.execute("select 1 from links limit 1").fetchone()
    added = set()
    with db:
        db.execute("update links set live=0")
        for k, u in urls.items():
            if (
                db.execute("insert or ignore into links(k,priority) values(?,?)", (k, 0)).rowcount
                and not first
            ):
                added.add(k)
            db.execute("update links set live=1 where k=?", (k,))
        for row in db.execute("select k from links where live and state='pending'").fetchall():
            k = row["k"]
            c = import_cache(urls[k])
            if c is not None:
                complete(db, k, c, now)
        for e in raw:
            rank = 1 if re.search(r"第.{1,3}[季期]|S0?[2-9]\b|Season [2-9]", e["name"], re.I) else 3
            k = ref(e["quark"])
            if k in added:
                rank = -1
            db.execute("update links set priority=? where k=? and priority>=0", (rank, k))
    return urls


def busy():
    if any(
        v["stage"] in ("queued", "running") for v in read(PR / "personal.json")["jobs"].values()
    ):
        return True
    if (HOME / "pause").exists():
        return True
    try:
        with (PR / "quark_sync.lock").open("rb") as f:
            fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except FileNotFoundError:
        pass
    except OSError:
        return True
    return False


def budget(db, now):
    g = db.execute("select * from gate").fetchone()
    if g["until"] > now:
        return g["reason"], g["until"]
    gap, hour, day = limits(db, now)
    last = db.execute("select max(at) from calls").fetchone()[0]
    if last is not None and last + gap > now:
        return "interval", last + gap
    for window, n, label in [(DAY, day, "day"), (3600, hour, "hour")]:
        # The nth most recent call determines when a rolling limit expires.
        if db.execute("select count(*) from calls where at>?", (now - window,)).fetchone()[0] >= n:
            start = db.execute(
                "select at from calls order by at desc limit 1 offset ?", (n - 1,)
            ).fetchone()[0]
            return label, start + window
    return "", 0


def failed(db, row, d, now, page_request=False):
    reason = d["error"]
    if reason in ("rate", "verify"):
        delay = max(DAY, d.get("delay", 0)) if reason == "rate" else 2**32
        db.execute("update gate set reason=?,until=?,errors=errors+1", (reason, now + delay))
        return
    if reason in ("expired", "review"):
        db.execute(
            """update links set state=?,due=?,stamp=?,progress=null,tries=0,restart=0,omitted=0
               where k=?""",
            (reason, now + 30 * DAY, now, row["k"]),
        )
        return
    # The counter is consecutive failures on this page, not token acquisitions.
    # Queued restart (1) retains the old cursor until a fresh root page succeeds.
    # Running restart (2) prevents repeatedly replaying a healthy prefix.
    tries = min(6, row["tries"] + 1)
    restart = row["restart"]
    if page_request and row["progress"] and not restart and tries >= 3:
        restart, tries = 1, 3
    delay = (900, 3600, 21600, DAY, 7 * DAY, 30 * DAY)[tries - 1]
    db.execute(
        "update links set state='deferred',due=?,tries=?,restart=? where k=?",
        (now + delay, tries, restart, row["k"]),
    )


def step(db, urls, key, ticket):
    now = time.time()
    gap = limits(db, now)[0]
    reason, until = budget(db, now)
    if reason and reason != "interval":
        return "", "", reason, until
    if busy():
        return "", "", "busy", now + 60
    if reason:
        return key, ticket, reason, until
    row = db.execute(
        """select * from links where live and due<=? order by
           case when state='deferred' then 1 when state='scanning' or stamp=0 then 0 else 2 end,
           (progress is null), (stamp>0),priority,due,rowid limit 1""",
        (now,),
    ).fetchone()
    if not row:
        return (
            "",
            "",
            "idle",
            db.execute("select min(due) from links where live").fetchone()[0] or now + 600,
        )
    k = row["k"]
    if k != key:
        ticket = ""
    try:
        work = (
            json.loads(row["progress"])
            if row["progress"] and row["restart"] != 1
            else dict(todo=[["", "", 1]], seen=[], folders={}, pages=0)
        )
        fid, path, page = work["todo"][0]
        if not (
            isinstance(work["folders"], dict)
            and isinstance(work["seen"], list)
            and type(work["pages"]) is int
            and type(page) is int
            and page > 0
        ):
            raise ValueError("invalid directory cursor")
    except (KeyError, IndexError, TypeError, ValueError):
        # A damaged cursor must not stop every other share at startup.
        with db:
            failed(db, row, {"error": "network"}, now)
            db.execute("update links set restart=1 where k=?", (k,))
        return "", "", "scanning", now + gap
    with db:
        now = time.time()
        db.execute("delete from calls where at<=?", (now - DAY,))
        db.execute("insert into calls values(?)", (now,))
    d = request(urls[k], ticket, fid, page)
    if (
        not ticket
        and not d.get("error")
        and not (isinstance(d.get("ticket"), str) and d["ticket"].strip())
    ):
        d = dict(error="network")
    with db:
        # Some directories consistently report a positive total but return no rows.
        # Retry once at the usual interval, then advance without claiming completeness.
        if ticket and d.get("error") == "empty":
            if not work.get("empty_retry"):
                work["empty_retry"] = True
                db.execute(
                    """update links set progress=?,state='deferred',due=?,tries=1,
                       restart=case when restart=1 then 2 else restart end where k=?""",
                    (dump(work), now + gap, k),
                )
                return k, ticket, "scanning", now + gap
            work["omitted"] = work.get("omitted", 0) + 1
            d = dict(rows=[], more=False)
        if d.get("error"):
            failed(db, row, d, now, bool(ticket))
            if d["error"] in ("rate", "verify"):
                return "", "", d["error"], db.execute("select until from gate").fetchone()[0]
            return "", "", "scanning", now + gap
        db.execute("update gate set reason='',until=0,errors=0")
        if not ticket:
            return k, d["ticket"], "scanning", now + gap
        work.pop("empty_retry", None)
        work["pages"] += 1
        work["todo"].pop(0)
        seen = set(work["seen"])
        for child, n, size in d["rows"]:
            if child and child not in seen:
                work["todo"].append([child, (path + "/" + n).strip("/"), 1])
                seen.add(child)
            if not child and kind(n):
                work["folders"].setdefault(path or "/", []).append([n, size])
        work["seen"] = sorted(seen)
        if d["more"]:
            work["todo"].insert(0, [fid, path, page + 1])
        omitted = work.get("omitted", 0)
        if not work["todo"]:
            complete(db, k, work["folders"], now, omitted)
            return "", "", "scanning", now + gap
        if len(seen) > 10000 or work["pages"] > 12000 or len(dump(work)) > 16000000:
            failed(db, row, {"error": "review"}, now)
            return "", "", "scanning", now + gap
        db.execute(
            """update links set progress=?,state='scanning',tries=0,omitted=?,
               restart=case when restart=1 then 2 else restart end where k=?""",
            (dump(work), omitted, k),
        )
        # Never erase a completed result, or a larger partial result on replay.
        if not row["stamp"] and not row["restart"] and not omitted and work["folders"]:
            write(HOME / (k + ".json"), dict(stamp=now, partial=True, folders=work["folders"]))
    return k, ticket, "scanning", now + gap


def status(db, reason, until):
    now = time.time()
    counts = dict(
        db.execute("select state,count(*) from links where live group by state").fetchall()
    )
    due, retry, isolated, omitted = db.execute(
        """select min(due), min(case when state='deferred' then due end),
           sum(state='deferred' and tries>=3), sum(omitted) from links where live"""
    ).fetchone()
    gate, allowed = budget(db, now)
    if gate in ("rate", "verify", "hour", "day"):
        reason, until = gate, allowed
    r = dict(
        interval=limits(db, now)[0],
        total=sum(counts.values()),
        states=counts,
        reason=reason,
        until=until,
        at=int(now),
        calls=db.execute("select count(*) from calls where at>?", (now - DAY,)).fetchone()[0],
        retryAt=int(retry or 0),
        isolated=int(isolated or 0),
        omitted=int(omitted or 0),
        nextDue=int(max(due, now, allowed, until)) if due is not None else 0,
    )
    bad = [
        z[0]
        for z in db.execute(
            "select k from links where live and state in ('expired','review') order by k"
        )
    ]
    if not (HOME / "inactive.json").exists() or read(HOME / "inactive.json") != bad:
        write(HOME / "inactive.json", bad)
    write(HOME / "status.json", r)
    return r


def main():
    if os.getenv("FANYU_SCAN") != "1" and "--seed" not in sys.argv:
        raise SystemExit("Set FANYU_SCAN=1 to start read-only inventory.")
    os.umask(0o077)
    HOME.mkdir(exist_ok=True, mode=0o700)
    lock = open(HOME / "scan.lock", "a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    db = database(HOME / "crawl.db")
    key = ticket = ""
    reload = 0
    if "--resume" in sys.argv:
        with db:
            db.execute("update gate set until=0,reason='' where reason='verify'")
    while True:
        if time.time() >= reload:
            urls = seed(db)
            reload = time.time() + 900
            if key not in urls:
                key = ticket = ""
        if "--seed" in sys.argv:
            print(status(db, "ready", 0))
            return
        key, ticket, reason, until = step(db, urls, key, ticket)
        status(db, reason, until)
        time.sleep(max(0.1, min(120, until - time.time())))


if __name__ == "__main__":
    main()

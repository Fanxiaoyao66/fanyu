"""Owner-initiated media recycling. Paths always come from the current Jellyfin scan."""

from collections import Counter
from contextlib import contextmanager
import ctypes
import errno
import json
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import stat
import tempfile
import time

from shelf_wait import Reject
from shelf_match import PR
from shelf_jobs import TV, MOV
from settings import MEDIA_MANAGE, JF_ROOT, JF_MOV_ROOT

ROOTS = ((JF_ROOT, TV, False), (JF_MOV_ROOT, MOV, True))

VIDEO = re.compile(r"\.(?:mkv|mp4|avi|webm|m4v|mov|ts|m2ts|mpg|mpeg)\Z", re.I)
SIDE = re.compile(
    r"(?:[._ -](?:[a-z0-9_-]{1,24}|简体|简中|繁體|繁中|中文|双语|字幕|弹幕)){0,5}\.(?:ass|ssa|srt|vtt|idx|sub|sup)\Z",
    re.I,
)
ID = re.compile(r"[a-f0-9]{32}\Z")
BUSY = {"queued", "running", "checking"}


def roots():
    return ROOTS


def resolve(jfpath, movie):
    """Only map explicitly paired, non-overlapping Jellyfin and local roots."""
    p = PurePosixPath(jfpath)
    if not p.is_absolute() or ".." in p.parts or not VIDEO.search(p.name):
        return None
    hits = []
    for remote, local, m in roots():
        base = PurePosixPath(remote)
        if (
            not base.is_absolute()
            or len(base.parts) < 2
            or ".." in base.parts
            or base not in p.parents
        ):
            continue
        if not local.is_absolute() or local == Path("/") or bool(movie) != m:
            return None
        rel = p.relative_to(base)
        if any(a.startswith(".") or any(ord(s) < 32 or s == "\\" for s in a) for a in rel.parts):
            return None
        hits.append((local, rel))
    return hits[0] if len(hits) == 1 else None


def store():
    p = PR / "media-recycle.json"
    return json.loads(p.read_bytes()) if p.exists() else {}


def save(records):
    with tempfile.NamedTemporaryFile(dir=PR, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(json.dumps(records, ensure_ascii=False, separators=(",", ":")).encode())
            f.flush()
            os.fsync(f.fileno())
            f.close()
            os.replace(tmp, PR / "media-recycle.json")
            sync_dir(os.open(PR, os.O_DIRECTORY | os.O_RDONLY))
        finally:
            f.close()
            tmp.unlink(missing_ok=True)


def sync_dir(fd):
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def visible(rows):
    """Hide a recycled file during Jellyfin's rescan, without hiding its replacement."""
    if not MEDIA_MANAGE:
        return rows
    hidden = set()
    for r in store().values():
        pair = resolve(r["path"], r["episode"] == 0)
        if pair and str(pair[0]) == r["root"] and not (pair[0] / pair[1]).exists():
            hidden.add(r["path"])
    return [r for r in rows if r.get("Path") not in hidden]


def decorate(client, view):
    client.media_index = {}
    if not MEDIA_MANAGE:
        return
    play = (getattr(client, "play_index", None) or {}).get("items", {})
    paths = getattr(client, "media_paths", {})

    def key(item):
        path = paths.get(str(item["id"]))
        return PurePosixPath(path) if path else None

    count = Counter(key(v) for x in play.values() for v in x["parts"])
    locations = Counter(PurePosixPath(p) for p in paths.values() if p)
    spanning = getattr(client, "spanning_items", set())
    for k, x in play.items():
        row = view["library"].get(k)
        if not row or row.get("mixed"):
            continue

        def position(v):
            return int(v["sn"]) if "seasons" in row else 0, int(v["ep"])

        positions = Counter(position(v) for v in x["parts"])
        for item in x["parts"]:
            path = paths.get(str(item["id"]))
            if (
                not path
                or str(item["id"]) in spanning
                or count[key(item)] != 1
                or locations[key(item)] != 1
                or positions[position(item)] != 1
                or not resolve(path, x.get("movie"))
            ):
                continue
            ep = int(item["ep"])
            sn = int(item["sn"]) if "seasons" in row else 0
            if bool(x.get("movie")) != (ep == 0):
                continue
            if ep == 0:
                row["manageable"] = True
            elif "seasons" in row:
                row.setdefault("manageableSeasons", {}).setdefault(str(sn), []).append(ep)
            else:
                row.setdefault("manageableEpisodes", []).append(ep)
            client.media_index[k, sn, ep] = dict(
                id=k, sn=sn, episode=ep, path=path, title=x["title"], jfId=str(item["id"])
            )


@contextmanager
def directory(root, rel):
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for name in rel.parent.parts:
            child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        if not os.access(".", os.W_OK, dir_fd=fd):
            raise Reject("番屿没有该媒体目录的写入权限")
        yield fd
    finally:
        os.close(fd)


def identity(fd, name):
    if not name or name in (".", "..") or "/" in name or "\\" in name:
        raise Reject("文件名不合法")
    try:
        st = os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(st.st_mode):
        raise Reject("不支持链接或非普通文件")
    return [st.st_size, st.st_mtime_ns, st.st_dev, st.st_ino]


def plan(fd, rel):
    stamp = identity(fd, rel.name)
    if not stamp:
        raise Reject("媒体文件已变动，请同步片库后重试")
    names = os.listdir(fd)
    files = [dict(name=rel.name, stamp=stamp)]
    # A shared stem can serve several encodes. In that case keep every sidecar.
    other = any(
        n != rel.name and VIDEO.search(n) and PurePosixPath(n).stem == rel.stem for n in names
    )
    if not other:
        for n in sorted(names):
            if not n.startswith(rel.stem) or not SIDE.fullmatch(n[len(rel.stem) :]):
                continue
            if any(
                n.startswith(PurePosixPath(video).stem + ".")
                and len(PurePosixPath(video).stem) > len(rel.stem)
                for video in names
                if VIDEO.search(video)
            ):
                continue
            proof = identity(fd, n)
            if proof:
                files.append(dict(name=n, stamp=proof))
    if len(files) > 64:
        raise Reject("同名字幕过多，请先核对目录")
    return files


def move(fd, src, dst):
    if identity(fd, dst) is not None:
        raise Reject("同名文件已存在，已停止操作")
    rename = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if rename is not None:
        if rename(fd, os.fsencode(src), fd, os.fsencode(dst), 1) == 0:
            return
        code = ctypes.get_errno()
        if code not in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP):
            raise OSError(code, "rename")
    # No replacement allowed even if another process writes between checks.
    os.link(src, dst, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
    try:
        os.unlink(src, dir_fd=fd)
    except OSError:
        os.unlink(dst, dir_fd=fd)
        raise


def unchanged(item, stamp):
    hidden = item.get("recycled")
    if not stamp or stamp[:2] != item["stamp"][:2]:
        return False
    return not hidden or hidden[2] != stamp[2] or stamp == hidden


def transfer(fd, row, restore):
    moves = []
    for i, f in enumerate(row["files"]):
        name = f["name"]
        hidden = ".fanyu-" + row["trashId"] + "-" + str(i) + ".trash"
        before, after = (hidden, name) if restore else (name, hidden)
        current = identity(fd, before)
        # mergerfs inode numbers may depend on the path, including after a rename.
        if current is None and restore and (identity(fd, after) or [])[:2] == f["stamp"][:2]:
            continue
        if not unchanged(f, current) or not restore and current != f["stamp"]:
            raise Reject("文件发生变化，请重新核对")
        if identity(fd, after) is not None:
            raise Reject("原位置已有文件，已停止恢复")
        moves.append((before, after, current))
    done = []
    try:
        for before, after, stamp in moves:
            if identity(fd, before) != stamp:
                raise Reject("文件已变化，操作取消")
            move(fd, before, after)
            done.append((before, after))
            if (identity(fd, after) or [])[:2] != stamp[:2]:
                raise Reject("文件校验不通过")
    except Exception:
        for before, after in reversed(done):
            move(fd, after, before)
        raise
    finally:
        sync_dir(os.dup(fd))


def summary(row):
    return dict(
        id=row["id"],
        title=row["title"],
        episode=row["episode"],
        sn=row["sn"],
        name=row["files"][0]["name"],
        sidecars=[item["name"] for item in row["files"][1:]],
        size=row["files"][0]["stamp"][0],
        trashId=row.get("trashId"),
        at=row.get("at"),
    )


def idle(state, k):
    j = state.current.get("jobs", {}).get(k, {})
    if j.get("stage") in BUSY or any(q.get("stage") in BUSY for q in j.get("parts", {}).values()):
        raise Reject("该作品有下载或入库任务，请稍后再试")
    if (
        k in state.info.get("following", [])
        or j.get("auto")
        or state.current.get("waiting", {}).get(k, {}).get("auto")
    ):
        raise Reject("该作品正在自动追更或等源，请先停用以免再次下载")


def notify(client, path, kind):
    if not getattr(client, "token", None):
        return False
    try:
        from shelf_jf import jf
        import urllib.request

        url = jf.JF + "/Library/Media/Updated"
        payload = json.dumps({"Updates": [dict(Path=path, UpdateType=kind)]}).encode()
        req = urllib.request.Request(
            url,
            data=payload,
            headers={"X-Emby-Token": client.token, "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=3) as res:
            return 200 <= res.status < 300
    except Exception:
        return False


def playing(client, ident):
    if not getattr(client, "token", None):
        return False
    from shelf_jf import jf

    try:
        sessions = jf.jf_req("/Sessions", client.token, _tries=1)
    except Exception:
        return False
    return any(str((s.get("NowPlayingItem") or {}).get("Id")) == ident for s in sessions)


def action(state, req):
    if not MEDIA_MANAGE:
        raise Reject("管理员未启用媒体回收站")
    act = req["action"]
    if act == "mediaList":
        with state.mutex:
            return dict(items=[summary(v) for v in reversed(list(store().values()))])
    if act in ("mediaPurge", "mediaPurgePreview"):
        try:
            return purge(state, req)
        except OSError:
            raise Reject("无法清理回收站文件，请检查权限后重试") from None
    restore = act == "mediaRestore"
    if not restore and act not in ("mediaPreview", "mediaTrash"):
        raise Reject("未知操作")
    try:
        with state.scanlock, state.mutex:
            if getattr(state, "restarting", False):
                raise Reject("设置更新中，请稍后再试")
            records = store()
            if restore:
                key = req.get("trashId")
                if not isinstance(key, str) or not ID.fullmatch(key) or key not in records:
                    raise Reject("该记录已恢复或不存在")
                row = records[key]
                if row.get("purging"):
                    raise Reject("文件已部分清理，请继续彻底删除")
                if row["trashId"] != key:
                    raise Reject("回收站记录异常")
            else:
                k, sn, ep = req.get("id"), req.get("sn", 0), req.get("ep")
                if type(ep) != int or type(sn) != int or not isinstance(k, str):
                    raise Reject("作品或集号不正确")
                hit = getattr(state.jf, "media_index", {}).get((k, sn, ep))
                if not hit or k not in state.info["library"]:
                    raise Reject("未找到唯一的本地媒体，请先同步 Jellyfin")
                row = hit.copy()
            idle(state, row["id"])
            pair = resolve(row["path"], row["episode"] == 0)
            if not pair:
                raise Reject("该文件不在允许管理的媒体目录内")
            root, rel = pair
            with directory(root, rel) as fd:
                if restore:
                    if row["root"] != str(root) or row["files"][0]["name"] != rel.name:
                        raise Reject("媒体路径已变化，请先检查目录映射")
                    transfer(fd, row, True)
                    del records[key]
                    save(records)
                else:
                    row.update(root=str(root), files=plan(fd, rel))
                    now = time.monotonic()
                    tokens = {
                        key: v
                        for key, v in getattr(state, "media_tokens", {}).items()
                        if v[0] > now
                    }
                    state.media_tokens = tokens
                    if act == "mediaPreview":
                        token = secrets.token_hex(24)
                        if len(tokens) >= 100:
                            tokens.pop(next(iter(tokens)))
                        tokens[token] = (now + 180, row)
                        return dict(
                            **summary(row),
                            token=token,
                            warning="仅移入本地回收站，保留夸克原文件。",
                        )
                    token = req.get("token")
                    if not isinstance(token, str) or tokens.pop(token, (0, None))[1] != row:
                        raise Reject("确认已过期或文件发生变化，请重新核对")
                    if playing(state.jf, row["jfId"]):
                        raise Reject("正在播放该文件，请停止后重试")
                    key = secrets.token_hex(16)
                    row.update(trashId=key, at=int(time.time()))
                    records[key] = row
                    # Journal before moving anything. Restore also handles partial moves after a crash.
                    save(records)
                    try:
                        transfer(fd, row, False)
                    except Exception:
                        if all(identity(fd, f["name"]) == f["stamp"] for f in row["files"]):
                            del records[key]
                            save(records)
                        raise
                    for i, f in enumerate(row["files"]):
                        f["recycled"] = identity(fd, ".fanyu-" + key + "-" + str(i) + ".trash")
                    save(records)
                    state.jf.media_index.pop((k, sn, ep), None)
            state.previews.pop(row["id"], None)
            state.pending.set()
        updated = notify(state.jf, row["path"], "Created" if restore else "Deleted")
        message = "已恢复到原位置" if restore else "已移入回收站"
        return dict(message=message + ("，正在同步片库" if updated else "，等待 Jellyfin 扫描"))
    except OSError:
        raise Reject("文件已变动或目录不可写，请同步片库并检查权限") from None


def purge(state, req):
    """Only previously recycled objects are eligible. Never accept a filesystem path."""
    key = req.get("trashId")
    if not isinstance(key, str) or not ID.fullmatch(key):
        raise Reject("回收站编号无效")
    with state.scanlock, state.mutex:
        records = store()
        row = records.get(key)
        if not row or row.get("trashId") != key:
            raise Reject("回收站已变化，请刷新")
        idle(state, row["id"])
        pair = resolve(row["path"], row["episode"] == 0)
        if not pair or str(pair[0]) != row["root"]:
            raise Reject("媒体目录映射已变动")
        with directory(*pair) as fd:
            media = []
            for i, item in enumerate(row["files"]):
                name = ".fanyu-" + key + "-" + str(i) + ".trash"
                stamp = identity(fd, name)
                if stamp is None and row.get("purging"):
                    continue
                if not unchanged(item, stamp):
                    raise Reject("回收站内容已改变，不能彻底删除")
                media.append((name, stamp))
            now = time.monotonic()
            tokens = {k: v for k, v in getattr(state, "purge_tokens", {}).items() if v[0] > now}
            state.purge_tokens = tokens
            if req["action"] == "mediaPurgePreview":
                token = secrets.token_hex(24)
                if len(tokens) >= 100:
                    tokens.pop(next(iter(tokens)))
                tokens[token] = (now + 120, key, media)
                return dict(**summary(row), token=token)
            token = req.get("token")
            if (
                req.get("confirm") != "永久删除"
                or not isinstance(token, str)
                or tokens.pop(token, (0, None, None))[1:] != (key, media)
            ):
                raise Reject("请重新确认彻底删除的文件")
            row["purging"] = True
            save(records)
            # Sidecars first. A failed operation can resume on the remaining hidden files only.
            for name, stamp in reversed(media):
                if identity(fd, name) != stamp:
                    raise Reject("文件已变动，停止删除")
                os.unlink(name, dir_fd=fd)
            sync_dir(os.dup(fd))
            del records[key]
            save(records)
            return dict(message="已从回收站彻底删除")

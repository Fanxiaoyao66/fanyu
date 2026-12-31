"""One explicit, bounded speed test at a time, scoped to the authenticated preview."""

import json
import re
import secrets
import subprocess
import threading
import time

from shelf_wait import Reject

TTL = 600


def lookup(state, key):
    row = getattr(state, "_speed_rows", {}).get(key)
    if not row:
        return None
    if row["status"] == "running" or time.time() - row["stamp"] < (
        TTL if row["status"] == "done" else 12
    ):
        return row
    return None


def selection(state, req):
    k, ep, version = req.get("id"), req.get("ep"), req.get("versionId")
    if not isinstance(version, str) or not re.fullmatch("[0-9a-f]{32}", version):
        raise Reject("请选择有效的片源版本")
    rows = state.versions(k, ep)
    matches = [r for r in rows if r["versionId"] == version]
    if len(matches) != 1 or k in state.info["blocked"]:
        raise Reject("所选文件已变化，请重新预览")
    return (k, ep, version), matches[0]


def action(state, req):
    """Called with state.mutex held. Never block the status socket on a network request."""
    k, ep, act = req.get("id"), req.get("ep"), req["action"]
    if act == "versions":
        items = state.versions(k, ep)
        speeds = {}
        for item in items:
            vid = item["versionId"]
            row = lookup(state, (k, ep, vid))
            if row:
                speeds[vid] = row
        return dict(items=items, speeds=speeds)
    key, selected = selection(state, req)
    version = key[2]
    if act == "switchVersion":
        return switch(state, req, key)
    cached = lookup(state, key)
    if cached:
        return cached
    if act == "speedStatus":
        return dict(status="error", message="测速记录已过期，请重新测速", stamp=int(time.time()))
    if act != "speedTest":
        raise Reject("未知操作")
    if selected["size"] < 96 * 1024**2:
        raise Reject("不足 96 MiB 的文件不进行测速")
    if state.error or not state.info.get("time"):
        raise Reject("同步尚未完成，请稍后再测速")
    rows = state._speed_rows = getattr(state, "_speed_rows", {})
    for old in list(rows):
        if not lookup(state, old):
            rows.pop(old)
    if any(v["status"] == "running" for v in rows.values()):
        raise Reject("已有一个测速在进行，请稍后再试")
    now = time.monotonic()
    if now - getattr(state, "_speed_started", -100) < 4:
        raise Reject("请稍候几秒再测下一个版本")
    pref = state.prefs(state.previews[k])
    command = state.cmd(
        k,
        state.idx[k],
        dict(mode="speed", ep=ep, versionId=version, run=secrets.token_hex(8), **pref),
    )
    running = dict(status="running", stamp=int(time.time()))
    rows[key] = running
    state._speed_started = now

    def work():
        result = dict(status="error", message="暂时无法测速，请检查夸克登录或重新预览")
        try:
            proc = subprocess.run(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=360,
                text=True,
                errors="replace",
            )
            line = next(l for l in proc.stdout.splitlines() if l.startswith("SHELF_SPEED="))
            value = json.loads(line.split("=", 1)[1])
            if proc.returncode == 0 and value.get("status") == "done":
                data = {f: value[f] for f in ("rate", "peak", "bytes", "seconds", "connections")}
                if all(type(n) in (int, float) and 0 <= n < 2**50 for n in data.values()):
                    result = dict(status="done", **data)
            elif value.get("status") == "error":
                result["message"] = value.get("message") or result["message"]
        except Exception:
            pass
        finally:
            with state.mutex:
                if rows.get(key) is running:
                    rows[key] = dict(result, stamp=int(time.time()))

    try:
        threading.Thread(target=work, name="fanyu-sample", daemon=True).start()
    except RuntimeError:
        rows.pop(key, None)
        raise Reject("暂时无法启动测速，请稍后再试") from None
    return running


def switch(state, req, key):
    import shelf_cancel as stops

    k, ep, version = key
    job = state.current["jobs"].get(k, {})
    part = job["parts"].get(str(ep), {}) if "parts" in job else job
    run = part.get("run")
    if (
        not run
        or run != req.get("cancelId")
        or part.get("stage") != "running"
        or part.get("cancelling")
    ):
        raise Reject("任务已变化，请刷新后再选择")
    previous = req.get("fromVersion")
    if previous == version:
        raise Reject("已经在下载此版本")
    try:
        with stops.publishing(run):
            snapshot = state.part_progress(k, part, private=True)
            row = snapshot.get("liveVersions", {}).get(str(ep), {})
            if (
                not row.get("canSwitch")
                or row.get("versionId") != previous
                or time.time() - row.get("stamp", time.time()) >= 6
            ):
                raise Reject("当前文件已完成或状态已变化，请刷新")
            if version not in row.get("choices", []):
                raise Reject("这个版本不在本次下载的候选中，请取消后重新选择")
            stops.queue_switch(run, ep, previous, version)
    except (stops.Cancelled, FileExistsError):
        raise Reject("正在取消或换源，请勿重复操作") from None
    except OSError:
        raise Reject("暂时无法提交换源请求") from None
    return {"ok": True}


def execute(ctl, x, pref, film_choice, ep, version):
    from shelf_source import pool_for
    from shelf_speed import sample

    # Rebuild from trusted catalog records. Never consume client-supplied files, URLs or paths.
    if not 1 <= ep <= 3000 or (x["movie"] and ep != 1):
        return "denied"
    pool, _ = pool_for(x, **pref, ttl=45, film_choice=film_choice if x["movie"] else None)
    candidates = [v for v in pool.get(ep, []) if v["versionId"] == version]
    if len(candidates) == 1:
        value = sample(ctl, candidates[0])
    else:
        value = dict(status="error", message="片源已变化，请重新预览后再测速")
    print("SHELF_SPEED=" + json.dumps(value, ensure_ascii=False), flush=True)
    return "speed"

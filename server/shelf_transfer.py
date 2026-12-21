"""Verified resumable downloads. One loopback aria2 worker per active file."""

import os, sys, json, time, tempfile, hashlib, urllib.request, urllib.parse, subprocess, socket, secrets, contextlib, threading, stat, shutil, ctypes, http.client
from pathlib import Path
from collections import deque
from settings import STORE

BASE = STORE / "transfer"


class TransferError(Exception):
    pass


def atomic(path, data, group=False):
    path = Path(path)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        if group:
            os.fchmod(f.fileno(), 0o600)
    os.replace(f.name, path)


def metric(obj):
    try:
        fd = os.open(
            BASE / "metrics.jsonl", os.O_CREAT | os.O_APPEND | os.O_WRONLY | os.O_NOFOLLOW, 0o600
        )
        with os.fdopen(fd, "a") as f:
            f.write(json.dumps({"at": int(time.time()), **obj}) + "\n")
    except OSError:
        pass


def media_ok(p):
    r = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-protocol_whitelist",
            "file",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "json",
            str(p),
        ],
        capture_output=True,
        timeout=40,
    )
    return not r.returncode and any(
        (s.get("width") or 0) > 0 and (s.get("height") or 0) > 0
        for s in json.loads(r.stdout).get("streams", [])
    )


def valid(p, size=0, md5="", video=False):
    if not p.is_file() or p.is_symlink() or not p.stat().st_size or (size and p.stat().st_size != size):
        return False
    if md5 and len(md5) == 32:
        with p.open("rb") as f:
            if hashlib.file_digest(f, "md5").hexdigest() != md5.lower():
                return False
    if video and not media_ok(p):
        return False
    return True


def publish(src, dst):
    # Atomic no-clobber rename even on a concurrent scan. Never overwrite a library file.
    import ctypes, errno

    libc = ctypes.CDLL(None, use_errno=True)
    if libc.renameat2(-100, os.fsencode(src), -100, os.fsencode(dst), 1) == 0:
        return
    e = ctypes.get_errno()
    if e not in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP):
        raise OSError(e, os.strerror(e))
    os.link(src, dst, follow_symlinks=False)
    os.unlink(src)


def crc64_file(p):
    fn = ctypes.CDLL("liblzma.so.5").lzma_crc64
    fn.argtypes = (ctypes.c_char_p, ctypes.c_size_t, ctypes.c_uint64)
    fn.restype = ctypes.c_uint64
    value = 0
    with p.open("rb") as f:
        while data := f.read(4 * 1024**2):
            value = fn(data, len(data), value)
    return value


def recovered(p, size, md5, resolve, ua):
    # A sparse aria2 file can have its full final length before it is complete.
    # Require a trusted checksum. Read only the first byte to obtain OSS metadata.
    if not size or not p.is_file() or p.is_symlink() or p.stat().st_size != size:
        return False
    if md5 and len(md5) == 32:
        return valid(p, size, md5)
    url, cookie = resolve()
    if not url.startswith("https://"):
        raise TransferError("unverified")
    headers = {
        "User-Agent": ua,
        "Cookie": cookie,
        "Referer": "https://pan.quark.cn/",
        "Range": "bytes=0-0",
        "Accept-Encoding": "identity",
    }
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=12) as response:
        if response.status != 206 or response.headers.get("Content-Range", "") != "bytes 0-0/" + str(
            size
        ):
            raise TransferError("unverified")
        value = response.headers.get("x-oss-hash-crc64ecma", "")
        if not value.isdigit():
            raise TransferError("unverified")
        response.read(1)
    return crc64_file(p) == int(value)


def read_status(poll, proc, done, total, cb):
    for tries in range(4):
        try:
            return poll()
        except (OSError, http.client.HTTPException) as e:
            if proc.poll() is not None or tries == 3:
                raise TransferError("rpc_timeout") from e
            metric(dict(kind="rpc_wait", done=done, size=total, attempt=tries + 1))
            cb(done, total, 0, 0)
            time.sleep(0.3 * (tries + 1))


def raw(url, cookie, ua, dst, cb, expect, slots, attempt, agent="https://pan.quark.cn/"):
    if any(c in url + cookie + ua for c in "\r\n\0") or not url.startswith(("https://", "http://")):
        raise TransferError("response")
    with socket.socket() as sk:
        sk.bind(("127.0.0.1", 0))
        port = sk.getsockname()[1]
    secret = secrets.token_hex(24)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def rpc(method, *args):
        data = json.dumps(
            {
                "id": 1,
                "jsonrpc": "2.0",
                "method": "aria2." + method,
                "params": ["token:" + secret, *args],
            }
        ).encode()
        with opener.open(
            urllib.request.Request(
                "http://127.0.0.1:%s/jsonrpc" % port, data, {"Content-Type": "application/json"}
            ),
            timeout=6 if method == "tellStatus" else 2,
        ) as r:
            return json.loads(r.read())["result"]

    with tempfile.TemporaryDirectory(prefix="fanyu-", dir="/dev/shm") as d:
        conf = Path(d) / "a.conf"
        conf.write_text("rpc-secret=" + secret + "\n")
        conf.chmod(0o600)
        cmd = [
            "aria2c",
            "--conf-path=" + str(conf),
            "--enable-rpc=true",
            "--rpc-listen-all=false",
            "--rpc-listen-port=" + str(port),
            "--disable-ipv6=true",
            "--enable-dht=false",
            "--enable-dht6=false",
            "--enable-peer-exchange=false",
            "--follow-torrent=false",
            "--follow-metalink=false",
            "--file-allocation=none",
            "--summary-interval=0",
            "--console-log-level=error",
            "--quiet=true",
            "--stop-with-process=" + str(os.getpid()),
        ]
        proc = subprocess.Popen(
            cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        finished = False
        try:
            for _ in range(70):
                try:
                    rpc("getVersion")
                    break
                except Exception:
                    if proc.poll() is not None:
                        raise TransferError("worker")
                    time.sleep(0.04)
            else:
                raise TransferError("startup")
            options = {
                "dir": str(dst.parent),
                "out": dst.name,
                "split": str(slots),
                "max-connection-per-server": str(slots),
                "min-split-size": "1M",
                "file-allocation": "none",
                "auto-file-renaming": "false",
                "allow-overwrite": "false",
                "continue": "true",
                "max-tries": "3",
                "retry-wait": "2",
                "timeout": "8",
                "connect-timeout": "6",
                "lowest-speed-limit": "0",
                "auto-save-interval": "3",
                "max-resume-failure-tries": "1",
                "user-agent": ua,
                "referer": agent,
                "header": ["Cookie: " + cookie, "Accept-Encoding: identity"],
            }
            gid = rpc("addUri", [url], options)
            last = time.monotonic()
            prev = 0
            points = deque()
            while True:
                st = read_status(
                    lambda: rpc(
                        "tellStatus",
                        gid,
                        [
                            "status",
                            "totalLength",
                            "completedLength",
                            "downloadSpeed",
                            "connections",
                            "errorCode",
                        ],
                    ),
                    proc,
                    prev,
                    expect,
                    cb,
                )
                size = int(st["totalLength"])
                done = int(st["completedLength"])
                speed = int(st["downloadSpeed"])
                if size and expect and size != expect:
                    raise TransferError("size")
                now = time.monotonic()
                if done > prev:
                    prev = done
                    last = now
                points.append((now, done))
                while len(points) > 1 and points[1][0] <= now - 22:
                    points.popleft()
                cb(done, size or expect, speed, int(st.get("connections") or 0))
                if st["status"] == "complete":
                    finished = True
                    return
                if st["status"] in ("error", "removed"):
                    raise TransferError("aria" + str(st.get("errorCode")))
                if now - last > 32 or (
                    attempt == 0
                    and now - points[0][0] >= 22
                    and done - points[0][1] < 22 * 384 * 1024
                    and (size - done) > 32 * 1024**2
                ):
                    raise TransferError("stall")
                time.sleep(0.55)
        finally:
            if proc.poll() is None:
                with contextlib.suppress(Exception):
                    rpc("forceShutdown")
                if finished:
                    try:
                        proc.wait(timeout=0.15)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    try:
                        proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()


def fetch(
    resolve,
    target,
    size,
    identity,
    ua,
    kind="episode",
    cb=lambda *a: None,
    md5="",
    video=True,
    slots=16,
    check=lambda: True,
    attempts=3,
):
    target = Path(target)
    size = int(size or 0)
    if target.exists() or target.is_symlink():
        raise FileExistsError(target)
    if not (0 <= size < 2**45):
        raise TransferError("size")
    digest = hashlib.sha256((str(identity) + "|" + str(size) + "|" + target.name).encode()).hexdigest()[
        :26
    ]
    part = target.parent / (".fanyu-" + digest + ".part")
    ctrl = Path(str(part) + ".aria2")
    if part.is_symlink() or ctrl.is_symlink():
        raise TransferError("path")
    if (
        size
        and shutil.disk_usage(target.parent).free
        < max(0, size - (part.stat().st_blocks * 512 if part.exists() else 0)) + 536870912
    ):
        raise TransferError("space")
    start = time.monotonic()
    last = "empty"
    peak = 0
    completed = 0

    def monitor(done, total, speed, n):
        nonlocal peak, completed
        completed = max(completed, done)
        peak = max(peak, speed)
        cb(done, total, speed, n)

    for i in range(attempts):
        if not check():
            raise TransferError("cancelled")
        if i:
            time.sleep(1 + i)
        try:
            restored = False
            if part.exists() and not ctrl.exists():
                restored = recovered(part, size, md5, resolve, ua)
            if not restored:
                if part.exists() and not ctrl.exists():
                    part.unlink()
                url, cookie = resolve()
                try:
                    raw(url, cookie, ua, part, monitor, size, slots if i != 1 else max(8, slots - 4), i)
                except (TransferError, OSError, http.client.HTTPException):
                    if (
                        not part.exists()
                        or ctrl.exists()
                        or not recovered(part, size, md5, resolve, ua)
                    ):
                        raise
                    restored = True
            if restored:
                monitor(size, size, 0, 0)
                metric(dict(kind="checksum_recovery", size=size, ok=True))
            if not valid(part, size, md5, video):
                if part.exists():
                    part.unlink()
                ctrl.unlink(missing_ok=True)
                raise TransferError("invalid")
            if not check():
                raise TransferError("cancelled")
            actual = part.stat().st_size
            with part.open("rb") as f:
                os.fsync(f.fileno())
            part.chmod(0o644)
            publish(part, target)
            ctrl.unlink(missing_ok=True)
            metric(
                dict(
                    kind=kind,
                    size=actual,
                    seconds=round(time.monotonic() - start, 3),
                    peak=peak,
                    retries=i,
                    recovered=restored,
                    ok=True,
                )
            )
            return True
        except (
            TransferError,
            OSError,
            TimeoutError,
            KeyError,
            ValueError,
            subprocess.SubprocessError,
            http.client.HTTPException,
        ) as e:
            last = str(e) if isinstance(e, TransferError) else type(e).__name__
            metric(dict(kind="attempt_error", reason=last, done=completed, size=size, attempt=i + 1))
            if isinstance(e, FileExistsError) or last in ("cancelled", "size"):
                break
    metric(
        dict(
            kind=kind,
            size=size,
            done=completed,
            seconds=round(time.monotonic() - start, 3),
            peak=peak,
            reason=last,
            retries=i,
            ok=False,
        )
    )
    raise TransferError(last)

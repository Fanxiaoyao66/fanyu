"""Verified resumable downloads. One loopback aria2 worker per active file."""

import os, sys, json, time, tempfile, hashlib, urllib.request, urllib.parse, subprocess, socket, secrets, contextlib, threading, stat, shutil, ctypes, http.client
from pathlib import Path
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


def checkpoint(run):
    if run:
        from shelf_cancel import check

        check(run)


def pause(seconds, run):
    if not run:
        time.sleep(seconds)
        return
    while seconds > 0:
        checkpoint(run)
        delay = min(seconds, 0.15)
        time.sleep(delay)
        seconds -= delay
    checkpoint(run)


def stop_child(proc):
    """Only stop the Popen handle dedicated to this transfer."""
    if proc.poll() is None:
        with contextlib.suppress(ProcessLookupError):
            proc.terminate()
        try:
            proc.wait(timeout=0.4)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            proc.wait()


@contextlib.contextmanager
def watching(proc, run):
    # The RPC client and communicate() can block independently of the meter tick.
    if not run:
        yield
        return
    from shelf_cancel import requested

    done = threading.Event()

    def monitor():
        while not done.wait(0.2):
            if requested(run):
                stop_child(proc)
                return

    watcher = threading.Thread(target=monitor, daemon=True)
    watcher.start()
    try:
        checkpoint(run)
        yield
    finally:
        done.set()
        watcher.join()
        if requested(run):
            stop_child(proc)
            checkpoint(run)


@contextlib.contextmanager
def temporary(run, *paths):
    """Only discard this operation's new regular files on cancellation."""
    if not run:
        yield
        return
    from shelf_cancel import Cancelled, requested

    checkpoint(run)
    parent = paths[0].parent
    root = parent.lstat()
    owned = [
        p
        for p in paths
        if p.parent == parent
        and p.name.startswith(".fanyu-")
        and p.name.endswith((".part", ".part.aria2", ".stage", ".unpack"))
        and not p.exists()
        and not p.is_symlink()
    ]
    try:
        yield
    except Exception as exc:
        if isinstance(exc, Cancelled) or requested(run):
            for p in owned:
                with contextlib.suppress(OSError):
                    if not stat.S_ISDIR(root.st_mode) or not os.path.samestat(root, parent.lstat()):
                        continue
                    info = p.lstat()
                    if stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                        p.unlink()
            if not isinstance(exc, Cancelled):
                checkpoint(run)
        raise


def capture(cmd, timeout, run, data=None):
    if not run:
        return subprocess.run(cmd, input=data, capture_output=True, timeout=timeout)
    checkpoint(run)
    with subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE if data is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as proc:
        with watching(proc, run):
            try:
                output, _ = proc.communicate(data, timeout=timeout)
            except Exception:
                stop_child(proc)
                raise
        return subprocess.CompletedProcess(cmd, proc.returncode, output)


def media_ok(p, run=""):
    r = capture(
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
        40,
        run,
    )
    return not r.returncode and any(
        (s.get("width") or 0) > 0 and (s.get("height") or 0) > 0
        for s in json.loads(r.stdout).get("streams", [])
    )


def valid(p, size=0, md5="", video=False, run=""):
    checkpoint(run)
    if (
        not p.is_file()
        or p.is_symlink()
        or not p.stat().st_size
        or (size and p.stat().st_size != size)
    ):
        return False
    if md5 and len(md5) == 32:
        digest = hashlib.md5()
        with p.open("rb") as f:
            while data := f.read(4 * 1024**2):
                checkpoint(run)
                digest.update(data)
        if digest.hexdigest() != md5.lower():
            return False
    if video and not media_ok(p, run=run):
        return False
    checkpoint(run)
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


def crc64_file(p, run=""):
    fn = ctypes.CDLL("liblzma.so.5").lzma_crc64
    fn.argtypes = (ctypes.c_char_p, ctypes.c_size_t, ctypes.c_uint64)
    fn.restype = ctypes.c_uint64
    value = 0
    with p.open("rb") as f:
        while data := f.read(4 * 1024**2):
            checkpoint(run)
            value = fn(data, len(data), value)
    return value


def recovered(p, size, md5, resolve, ua, run=""):
    checkpoint(run)
    # A sparse aria2 file can have its full final length before it is complete.
    # Require a trusted checksum. Read only the first byte to obtain OSS metadata.
    if not size or not p.is_file() or p.is_symlink() or p.stat().st_size != size:
        return False
    if md5 and len(md5) == 32:
        return valid(p, size, md5, run=run)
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
    with urllib.request.urlopen(
        urllib.request.Request(url, headers=headers), timeout=12
    ) as response:
        if response.status != 206 or response.headers.get(
            "Content-Range", ""
        ) != "bytes 0-0/" + str(size):
            raise TransferError("unverified")
        value = response.headers.get("x-oss-hash-crc64ecma", "")
        if not value.isdigit():
            raise TransferError("unverified")
        response.read(1)
    return crc64_file(p, run=run) == int(value)


def read_status(poll, proc, done, total, cb, run=""):
    for tries in range(4):
        checkpoint(run)
        try:
            return poll()
        except (OSError, http.client.HTTPException) as e:
            if proc.poll() is not None or tries == 3:
                raise TransferError("rpc_timeout") from e
            metric(dict(kind="rpc_wait", done=done, size=total, attempt=tries + 1))
            cb(done, total, 0, 0)
            pause(0.3 * (tries + 1), run)


def raw(url, cookie, ua, dst, cb, expect, slots, attempt, agent="https://pan.quark.cn/", run=""):
    checkpoint(run)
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
        with watching(proc, run):
            finished = False
            try:
                for _ in range(70):
                    checkpoint(run)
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
                checkpoint(run)
                gid = rpc("addUri", [url], options)
                last = time.monotonic()
                prev = 0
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
                        run,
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
                    cb(done, size or expect, speed, int(st.get("connections") or 0))
                    if st["status"] == "complete":
                        finished = True
                        return
                    if st["status"] in ("error", "removed"):
                        raise TransferError("aria" + str(st.get("errorCode")))
                    if now - last > 32:
                        raise TransferError("stall")
                    pause(0.55, run)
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
    run="",
):
    checkpoint(run)
    target = Path(target)
    size = int(size or 0)
    if target.exists() or target.is_symlink():
        raise FileExistsError(target)
    if not 0 <= size < 2**45:
        raise TransferError("size")
    digest = hashlib.sha256(
        (str(identity) + "|" + str(size) + "|" + target.name).encode()
    ).hexdigest()[:26]
    part = target.parent / (".fanyu-" + digest + ".part")
    ctrl = Path(str(part) + ".aria2")
    if part.is_symlink() or ctrl.is_symlink():
        raise TransferError("path")
    allocated = getattr(part.stat(), "st_blocks", 0) * 512 if part.exists() else 0
    if size and shutil.disk_usage(target.parent).free < max(0, size - allocated) + 536870912:
        raise TransferError("space")
    with temporary(run, part, ctrl):
        return download(
            resolve,
            target,
            size,
            identity,
            ua,
            kind,
            cb,
            md5,
            video,
            slots,
            check,
            attempts,
            run,
            part,
            ctrl,
        )


def download(
    resolve,
    target,
    size,
    identity,
    ua,
    kind,
    cb,
    md5,
    video,
    slots,
    check,
    attempts,
    run,
    part,
    ctrl,
):
    start = time.monotonic()
    last = "empty"
    peak = completed = 0
    optional = {"run": run} if run else {}

    def monitor(done, total, speed, n):
        nonlocal peak, completed
        checkpoint(run)
        completed = max(completed, done)
        peak = max(peak, speed)
        cb(done, total, speed, n)

    for i in range(attempts):
        checkpoint(run)
        if not check():
            raise TransferError("cancelled")
        if i:
            pause(1 + i, run)
        try:
            restored = False
            if part.exists() and not ctrl.exists():
                restored = recovered(part, size, md5, resolve, ua, **optional)
            checkpoint(run)
            if not restored:
                if part.exists() and not ctrl.exists():
                    part.unlink()
                url, cookie = resolve()
                checkpoint(run)
                try:
                    raw(
                        url,
                        cookie,
                        ua,
                        part,
                        monitor,
                        size,
                        slots if i != 1 else max(8, slots - 4),
                        i,
                        **optional,
                    )
                except (TransferError, OSError, http.client.HTTPException):
                    checkpoint(run)
                    if (
                        not part.exists()
                        or ctrl.exists()
                        or not recovered(part, size, md5, resolve, ua, **optional)
                    ):
                        raise
                    restored = True
            checkpoint(run)
            if restored:
                monitor(size, size, 0, 0)
                metric(dict(kind="checksum_recovery", size=size, ok=True))
            if not valid(part, size, md5, video, **optional):
                checkpoint(run)
                if part.exists():
                    part.unlink()
                ctrl.unlink(missing_ok=True)
                raise TransferError("invalid")
            checkpoint(run)
            if not check():
                raise TransferError("cancelled")
            actual = part.stat().st_size
            with part.open("rb") as f:
                os.fsync(f.fileno())
            part.chmod(0o644)
            checkpoint(run)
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
            checkpoint(run)
            last = str(e) if isinstance(e, TransferError) else type(e).__name__
            metric(
                dict(kind="attempt_error", reason=last, done=completed, size=size, attempt=i + 1)
            )
            if isinstance(e, FileExistsError) or last in ("cancelled", "size"):
                break
    checkpoint(run)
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

"""One bounded aria2 sample for an already resolved release, never a library download."""

import errno
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

import shelf_pipeline as pipeline
import shelf_transfer as tr

MIB = 1024**2
MIN_SIZE = 96 * MIB
MAX_SAMPLE = 192 * MIB
MAX_SECONDS = 10
RESERVE = 512 * MIB
FILE_ID = re.compile(r"[A-Za-z0-9_-]{1,160}")


class _Enough(Exception):
    """Unwind raw() through its normal per-worker shutdown and reap path."""


class _Changed(Exception):
    """The server now advertises a different file size."""


def _error(message):
    return {"status": "error", "message": message}


def _measure(ctl, path, size, limit, url, cookie):
    received = peak = connections = 0
    elapsed = 0.0

    def tick(done, total, rate, count):
        nonlocal received, peak, connections, elapsed
        if total not in (0, size) or done < received or done > size:
            raise _Changed()
        elapsed = monotonic() - start
        received = done
        peak = max(peak, rate)
        connections = max(connections, count)
        if done >= limit or elapsed >= MAX_SECONDS:
            raise _Enough()
        if shutil.disk_usage(path.parent).free < RESERVE // 2:
            raise OSError(errno.ENOSPC, "space")

    # Exclude share inspection, account save, URL renewal and shutdown latency.
    start = monotonic()
    try:
        tr.raw(url, cookie, ctl.UA_DL, path, tick, size, 16, 0)
    except _Enough:
        pass
    else:
        return _error("未取得完整测速数据，请稍后重试。")
    if not received or elapsed <= 0:
        return _error("未收到有效测速数据，请稍后重试。")
    average = int(received / elapsed)
    return {
        "status": "done",
        "rate": average,
        "peak": max(average, int(peak)),
        "bytes": int(received),
        "seconds": max(0.001, round(elapsed, 3)),
        "connections": int(connections),
    }


def sample(ctl, candidate):
    """Measure one exact account file. Never return upstream details or try a fallback."""
    message = "所选版本信息不完整，请重新预览片源。"
    try:
        size = candidate["size"]
        source_id = str(candidate["fid"])
        if (
            candidate["kind"] not in ("video", "archive")
            or type(size) is not int
            or not 0 < size < 2**45
            or type(candidate["fid"]) not in (str, int)
            or not candidate["fid"]
            or type(candidate["folder"]) not in (str, int)
            or not FILE_ID.fullmatch(source_id)
            or not candidate["name"]
            or not candidate["link"]
            or not FILE_ID.fullmatch(str(candidate["folder"]))
        ):
            return _error(message)
        if size < MIN_SIZE:
            return _error("文件小于 96 MiB，已跳过测速以免下载完整文件。")
        limit = min(MAX_SAMPLE, size // 3)

        # Use the service data volume, not a media directory or Docker's small /tmp.
        # Leave room for the poll interval, control files and ordinary service writes.
        message = "测速临时目录不可用，请检查存储空间和写入权限。"
        base = Path(tr.BASE)
        if base.is_symlink() or not base.is_dir():
            return _error(message)
        if shutil.disk_usage(base).free < limit + RESERVE:
            return _error("临时空间不足，已跳过测速。")
        with tempfile.TemporaryDirectory(dir=base, prefix=".speed-") as folder:
            message = "所选文件无法转存，请检查夸克登录状态或重新预览。"
            saved = pipeline.pick_files([candidate])[source_id]
            account_id = str(saved["fid"])
            if (
                type(saved["fid"]) not in (str, int)
                or not saved["fid"]
                or not FILE_ID.fullmatch(account_id)
                or saved["size"] != size
            ):
                raise _Changed()
            message = "暂时无法获取夸克下载地址，请稍后重试。"
            url, cookie = pipeline.account_url(account_id)
            parts = urlsplit(url)
            if (
                parts.scheme != "https"
                or not parts.hostname
                or parts.username is not None
                or parts.password is not None
                or re.search(r"[\x00-\x20\\]", url)
            ):
                return _error(message)
            message = "本次测速未完成，请稍后重试。"
            # A normal transfer may have consumed the available space during account save.
            if shutil.disk_usage(base).free < limit + RESERVE:
                return _error("临时空间不足，已停止测速。")
            return _measure(ctl, Path(folder) / "sample.part", size, limit, url, cookie)
    except _Changed:
        return _error("所选版本已变化，请重新预览。")
    except (TimeoutError, subprocess.TimeoutExpired):
        return _error("测速请求超时，请稍后重试。")
    except OSError as exc:
        if exc.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", -1)):
            return _error("测速临时空间不足，已停止。")
        return _error(message)
    except Exception as exc:  # noqa: BLE001 - worker errors may contain private links
        if exc.args and exc.args[0] == "size":
            return _error("所选版本已变化，请重新预览。")
        if exc.args and exc.args[0] in ("stall", "rpc_timeout"):
            return _error("测速请求超时，请稍后重试。")
        return _error(message)

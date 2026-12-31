"""Per-run stop requests shared by the authenticated queue and its transfer subprocess."""

import contextlib
import os
import re
import threading

from shelf_match import PR


class Cancelled(Exception):
    """The user stopped this specific download attempt."""


def _marker(run):
    if not isinstance(run, str) or not re.fullmatch("[0-9a-f]{16}", run):
        raise ValueError("invalid download run")
    return PR / (".cancel-" + run)


def requested(run):
    if not run:
        return False
    try:
        _marker(run).lstat()
    except FileNotFoundError:
        return False
    return True


def check(run):
    if requested(run):
        raise Cancelled()
    _check_switch(run)


_local_lock = threading.Lock()


@contextlib.contextmanager
def _commit_lock():
    # The queue and its workers can run under different UIDs. The private directory
    # is shared across them. Lock only the final rename or creation of a stop marker.
    if os.name != "posix":
        with _local_lock:
            yield
        return
    import fcntl

    fd = os.open(PR, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


@contextlib.contextmanager
def publishing(run):
    if not run:
        yield
        return
    with _commit_lock():
        check(run)
        yield


def request(run):
    marker = _marker(run)
    with _commit_lock():
        try:
            fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            return
        os.close(fd)


def clear(run):
    _marker(run).unlink(missing_ok=True)


class SwitchVersion(Cancelled):
    """Stop only this file attempt, inside its worker thread."""

    def __init__(self, version):
        self.version = version


_scope = threading.local()


def _switch_path(run, ep):
    _marker(run)
    if type(ep) is not int or not 1 <= ep <= 3000:
        raise ValueError("invalid episode")
    return PR / (".switch-" + run + "-" + str(ep))


def queue_switch(run, ep, previous, version):
    # Caller holds the same lock as the final publish check.
    if not all(isinstance(v, str) and re.fullmatch("[0-9a-f]{32}", v) for v in (previous, version)):
        raise ValueError("invalid version")
    path = _switch_path(run, ep)
    import tempfile

    if os.path.lexists(path):
        raise FileExistsError(path)
    with tempfile.NamedTemporaryFile("w", dir=PR, delete=False) as f:
        f.write(previous + " " + version)
    try:
        # All writers hold _commit_lock. Atomic rename also works without hard-link support.
        os.replace(f.name, path)
    except OSError:
        os.unlink(f.name)
        raise


@contextlib.contextmanager
def watch_version(run, ep, current, choices):
    if not current or len(choices) < 2:
        yield
        return
    _scope.current = (run, _switch_path(run, ep), current, choices)
    try:
        yield
    finally:
        _scope.current = None


def _check_switch(run):
    scope = getattr(_scope, "current", None)
    if not scope or scope[0] != run:
        return
    _, path, current, choices = scope
    try:
        if not path.exists() or path.is_symlink():
            return
        previous, target = path.read_text().split()
    except (FileNotFoundError, ValueError):
        return
    if previous == current and target != previous and target in choices:
        raise SwitchVersion(target)


def clear_switch(run, ep):
    _switch_path(run, ep).unlink(missing_ok=True)


def live_transfers(snapshot, job):
    if job["stage"] != "running" or job.get("cancelling"):
        return []
    import time

    items = []
    for key, row in snapshot.get("liveVersions", {}).items():
        ep = int(key)
        if ep in snapshot.get("done", []) or ep in snapshot.get("failed", []):
            continue
        active = time.time() - row.get("stamp", 0) < 6
        pending = row.get("switching", False) or _switch_path(job["run"], ep).exists()
        items.append(
            dict(
                ep=ep,
                versionId=row["versionId"],
                switching=pending,
                canSwitch=bool(active and row.get("canSwitch") and not pending),
                average=row.get("average", 0),
                seconds=row.get("seconds", 0),
                rate=row.get("rate", 0) if active else 0,
                slow=bool(active and not pending and row.get("slow")),
            )
        )
    return items

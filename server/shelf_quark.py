"""A single in-memory login shared by authenticated Fanyu clients."""

import base64, io, os, secrets, subprocess, sys, threading, time
from pathlib import Path

from settings import PR, APP, QUARK_FILE

ALERT = PR / "cookie-alert.json"


def png(url):
    import qrcode

    if not url.startswith("https://su.quark.cn/4_eMHBJ?token=") or len(url) > 1100:
        raise ValueError()
    stream = io.BytesIO()
    qr = qrcode.QRCode(box_size=6, border=4)
    qr.add_data(url)
    qr.make_image().save(stream, format="PNG")
    return base64.b64encode(stream.getvalue()).decode("ascii")


def events(mode):
    cmd = [sys.executable, str(APP / "quark/login.py"), mode]
    with subprocess.Popen(
        cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True
    ) as proc:
        for line in proc.stdout:
            op, _, value = line.strip().partition(" ")
            if op == "qr" and mode == "login":
                yield "qr", png(value)
            elif op in ("valid", "expired", "unknown", "verifying", "timeout", "mismatch", "changed"):
                yield op, ""


class QuarkSession:
    def __init__(self):
        self.lock = threading.RLock()
        self.incident = ""
        self.phase = "unknown"
        self.image = ""
        self.running = ""
        self.deadline = self.last_start = self.last_login = self.next_check = 0
        self.alert_stamp = None

    def _launch(self, mode):
        self.running = mode
        self.last_start = time.monotonic()
        if mode == "login":
            self.phase, self.image = "starting", ""
            self.last_login = self.last_start
        threading.Thread(target=self._work, args=(mode,), daemon=True).start()

    def _work(self, mode):
        result = "unknown"
        try:
            for op, value in events(mode):
                with self.lock:
                    if op == "qr":
                        self.phase, self.image, self.deadline = op, value, time.monotonic() + 120
                    elif op == "verifying":
                        self.phase, self.image = op, ""
                    else:
                        result = op
        except Exception:
            result = "unknown"
        with self.lock:
            self.running, self.image = "", ""
            if result == "valid":
                self.incident, self.phase = "", "valid"
            elif result == "expired":
                self.incident = self.incident or secrets.token_hex(8)
                self.phase = "expired"
            elif mode == "login":
                self.phase = result
            elif not self.incident:
                self.phase = "unknown"
            self.next_check = time.monotonic() + (600 if result == "valid" else 60)

    def status(self, force=False):
        # The hourly checker can wake a sleeping browser check. A stale alert
        # alone never triggers login, even immediately after a manual update.
        with self.lock:
            now = time.monotonic()
            try:
                stamp = ALERT.stat().st_mtime_ns
            except OSError:
                stamp = None
            changed = stamp is not None and stamp != self.alert_stamp
            self.alert_stamp = stamp
            if not self.running and (
                now >= self.next_check or ((force or changed) and now - self.last_start > 12)
            ):
                self._launch("check")
            return {"incident": self.incident, "checking": self.running == "check"}

    def poll(self, start=False):
        with self.lock:
            now = time.monotonic()
            if start and not self.running and now - self.last_login >= 8:
                self._launch("login")
            if self.running == "check":
                return {"phase": "checking", "incident": self.incident}
            reply = {"phase": self.phase, "incident": self.incident}
            if self.phase == "qr":
                if self.deadline <= now:
                    reply["phase"] = "verifying"
                else:
                    reply.update(image=self.image, seconds=max(1, int(self.deadline - now)))
            return reply

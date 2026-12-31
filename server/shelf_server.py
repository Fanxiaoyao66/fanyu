"""HTTP transport for the public catalog and authenticated personal state."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from pathlib import Path
import ipaddress, os, shutil, re, socket, threading, json
from settings import SITE, APP, ADDR, PORT, HOSTS, LAN
from shelf_wait import Reject

WEB = {
    "/": ("shelf.html", "text/html; charset=utf-8"),
    "/index.html": ("shelf.html", "text/html; charset=utf-8"),
    "/mode.js": ("mode.js", "text/javascript; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/player.js": ("player.js", "text/javascript; charset=utf-8"),
    "/player.css": ("player.css", "text/css; charset=utf-8"),
    "/hls.min.js": ("hls.min.js", "text/javascript; charset=utf-8"),
    "/ass.min.js": ("ass.min.js", "text/javascript; charset=utf-8"),
    "/personal.js": ("personal.js", "text/javascript; charset=utf-8"),
    "/theme.css": ("theme.css", "text/css; charset=utf-8"),
    "/mark.svg": ("mark.svg", "image/svg+xml"),
}


class Shelf(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "Shelf"
    sys_version = ""

    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(20)

    def do_HEAD(self):
        self.do_GET(True)

    def do_POST(self):
        host = self.headers.get("Host", "")
        if (
            self.path not in ("/api/personal", "/api/player")
            or host.split(":")[0].lower() not in HOSTS
            or self.headers.get("Origin") != "http://" + host
            or self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin"
            or self.headers.get("Content-Type") != "application/json"
            or self.headers.get("Transfer-Encoding")
            or not self.headers.get("X-Shelf-Key")
        ):
            self.send_error(403)
            return
        if self.path == "/api/player":
            from shelf_player import Media

            return Media(self).do_POST()
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if not 1 <= n <= 16384:
                raise ValueError()
            request = json.loads(self.rfile.read(n))
            if n > 300 and request.get("action") != "manualConfirm":
                raise ValueError()
            request["key"] = self.headers["X-Shelf-Key"]
            try:
                status, body = self.server.state.action(request)
            except Reject as exc:
                status, body = 409, {"error": str(exc)}
        except Exception:
            status, body = 503, {"error": "个人片库暂时不可用"}
        buf = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        if len(buf) > 1500 and "gzip" in self.headers.get("Accept-Encoding", ""):
            import gzip

            buf = gzip.compress(buf, compresslevel=2)
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(buf)))
        self.end_headers()
        self.wfile.write(buf)

    def do_GET(self, head=False):
        if self.headers.get("Host", "").split(":")[0].lower() not in HOSTS:
            self.send_error(403)
            return
        if (
            self.headers.get("Sec-Fetch-Site") == "cross-site"
            and self.headers.get("Sec-Fetch-Mode") != "navigate"
        ):
            self.send_error(403)
            return
        path = self.path.partition("?")[0]
        if path.startswith("/play/"):
            from shelf_player import Media

            return Media(self).do_GET()
        art = False
        gz = False
        if path in WEB:
            name, mime = WEB[path]
            p = APP / name
        elif path == "/catalog.js":
            gz = "gzip" in self.headers.get("Accept-Encoding", "")
            p = SITE / ("catalog.js.gz" if gz else "catalog.js")
            mime = "text/javascript; charset=utf-8"
        elif re.fullmatch("/p/[a-f0-9]{24}", path):
            p = SITE / path[1:]
            art = True
        else:
            self.send_error(404)
            return
        if not p.is_file() or p.is_symlink():
            self.send_error(404)
            return
        try:
            with p.open("rb") as f:
                if art:
                    magic = f.read(12)
                    f.seek(0)
                    mime = (
                        "image/jpeg"
                        if magic[:2] == b"\xff\xd8"
                        else "image/png"
                        if magic[:4] == b"\x89PNG"
                        else "image/webp"
                    )
                st = os.fstat(f.fileno())
                tag = '"%x.%x"' % (st.st_mtime_ns, st.st_size)
                same = self.headers.get("If-None-Match") == tag
                self.send_response(304 if same else 200)
                self.send_header("Content-Type", mime)
                self.send_header("ETag", tag)
                self.send_header(
                    "Cache-Control",
                    "private, max-age=2592000, immutable" if art else "private, no-cache",
                )
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header(
                    "Content-Security-Policy",
                    "default-src 'none'; script-src 'self'; connect-src 'self'; media-src 'self' blob:; worker-src 'self' blob:; font-src 'self' data:; img-src 'self' data: https://image.tmdb.org https://s4.anilist.co https://s.anilist.co; style-src 'self' 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'; object-src 'none'",
                )
                if path == "/catalog.js":
                    self.send_header("Vary", "Accept-Encoding")
                if gz:
                    self.send_header("Content-Encoding", "gzip")
                if not same:
                    self.send_header("Content-Length", str(st.st_size))
                self.end_headers()
                if not same and not head:
                    shutil.copyfileobj(f, self.wfile, 262144)
        except (ConnectionError, TimeoutError):
            pass


class PrivateServer(ThreadingHTTPServer):
    request_queue_size = 64

    def verify_request(self, req, addr):
        return any(ipaddress.ip_address(addr[0]) in net for net in LAN)

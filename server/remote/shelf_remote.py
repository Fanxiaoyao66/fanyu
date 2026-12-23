"""Authenticated FRP endpoint. No LAN fallback, even when the client sets a local Host."""

import os, sys, ssl, hashlib, hmac, secrets, socket, json, threading, time, collections
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
from urllib.parse import parse_qs
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shelf_server import Shelf

HOST = os.environ["FANYU_REMOTE_HOST"]
ORIGIN = "https://" + HOST
COOKIE = "__Host-fanyu"
TTL = 86400
CRED = Path(os.environ["CREDENTIALS_DIRECTORY"])
AUTH = json.loads((CRED / "login").read_bytes())
from settings import PR

KEY = (PR / "access.key").read_text().strip()
assert 30 <= len(KEY) <= 64 and KEY.isascii()
LOGIN = Path(__file__).with_name("remote_login.html").read_bytes()
SESSION = {}
LOCK = threading.Lock()
TRIES = collections.deque()
HASHERS = threading.BoundedSemaphore(2)


def session_id(token):
    return hashlib.sha256(token.encode()).digest()


def verify(name, password):
    now = time.monotonic()
    with LOCK:
        while TRIES and now - TRIES[0] > 60:
            TRIES.popleft()
        if len(TRIES) >= 36:
            return None
        TRIES.append(now)
    if not HASHERS.acquire(False):
        return None
    try:
        digest = hashlib.scrypt(
            password.encode(),
            salt=bytes.fromhex(AUTH["salt"]),
            n=32768,
            r=8,
            p=1,
            dklen=32,
            maxmem=67108864,
        )
        return hmac.compare_digest(digest.hex(), AUTH["digest"]) and hmac.compare_digest(
            name.encode(), b"fanyu"
        )
    finally:
        HASHERS.release()


class Remote(Shelf):
    def send_header(self, k, v):
        if k.lower() == "cache-control":
            v = "private, no-store"
        if k.lower() in ("referrer-policy", "x-content-type-options", "x-frame-options"):
            return
        return super().send_header(k, v)

    def end_headers(self):
        super().send_header("X-Content-Type-Options", "nosniff")
        super().send_header("Referrer-Policy", "same-origin")
        super().send_header("X-Frame-Options", "DENY")
        super().send_header("Cross-Origin-Resource-Policy", "same-origin")
        super().end_headers()

    def respond(self, code, body=b"", mime="text/plain; charset=utf-8", location=None, token=None):
        self.close_connection = True
        self.send_response(code)
        self.send_header("Connection", "close")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
        )
        if code == 429:
            self.send_header("Retry-After", "60")
        if location:
            self.send_header("Location", location)
        if token is not None:
            self.send_header(
                "Set-Cookie",
                COOKIE
                + "="
                + token
                + "; Path=/; Max-Age="
                + str(TTL if token else 0)
                + "; Secure; HttpOnly; SameSite=Lax",
            )
        self.end_headers()
        if body and self.command != "HEAD":
            self.wfile.write(body)

    def login(self, error="", status=200):
        body = LOGIN.replace(b"<!--error-->", error.encode())
        return self.respond(status, body, "text/html; charset=utf-8")

    def host_ok(self):
        return (
            self.headers.get_all("Host") == [HOST]
            and self.path.startswith("/")
            and not self.headers.get("Transfer-Encoding")
        )

    def token(self):
        try:
            c = SimpleCookie()
            c.load(self.headers.get("Cookie", ""))
            return session_id(c[COOKIE].value)
        except Exception:
            return None

    def authorized(self):
        sid = self.token()
        with LOCK:
            return SESSION.get(sid, 0) > time.monotonic()

    def internal(self):
        # Only reached on authenticated requests. Never forward client-chosen trust headers.
        for k, v in [("Host", "localhost"), ("Origin", "http://localhost"), ("X-Shelf-Key", KEY)]:
            del self.headers[k]
            self.headers[k] = v

    def do_GET(self, head=False):
        if not self.host_ok():
            return self.respond(403)
        path = self.path.partition("?")[0]
        if path == "/login":
            return self.respond(303, location="/") if self.authorized() else self.login()
        if not self.authorized():
            if path in ("/", "/index.html"):
                return self.respond(303, location="/login")
            return self.respond(401)
        if (
            self.headers.get("Sec-Fetch-Site") in ("same-site", "cross-site")
            and self.headers.get("Sec-Fetch-Mode") != "navigate"
        ):
            return self.respond(403)
        self.internal()
        return super().do_GET(head)

    def do_POST(self):
        if (
            not self.host_ok()
            or self.headers.get_all("Origin") != [ORIGIN]
            or self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin"
        ):
            return self.respond(403)
        if self.path == "/auth/login":
            if self.headers.get_content_type() != "application/x-www-form-urlencoded":
                return self.respond(415)
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 1 <= size <= 1024:
                    raise ValueError()
                fields = parse_qs(
                    self.rfile.read(size).decode("ascii"), strict_parsing=True, max_num_fields=2
                )
                (name,) = fields.get("username", [])
                (password,) = fields.get("password", [])
                ok = verify(name, password)
            except (ValueError, UnicodeError):
                ok = False
            if ok is None:
                return self.login("尝试次数过多，请稍后再试。", 429)
            if not ok:
                return self.login("账号或密码有误，请重新输入。", 401)
            token = secrets.token_urlsafe(32)
            now = time.monotonic()
            with LOCK:
                for k in [k for k, t in SESSION.items() if t <= now]:
                    SESSION.pop(k, None)
                SESSION.pop(self.token(), None)
                while len(SESSION) >= 20:
                    SESSION.pop(next(iter(SESSION)))
                SESSION[session_id(token)] = now + TTL
            return self.respond(303, location="/", token=token)
        if self.path == "/auth/logout":
            with LOCK:
                SESSION.pop(self.token(), None)
            return self.respond(204, token="")
        if self.path not in ("/api/personal", "/api/player"):
            return self.respond(404)
        if not self.authorized():
            return self.respond(
                401, '{"error":"登录已过期"}'.encode(), "application/json; charset=utf-8"
            )
        self.internal()
        self.media_secure = True
        return super().do_POST()


class Endpoint(ThreadingHTTPServer):
    request_queue_size = 64

    def process_request_thread(self, sock, addr):
        try:
            sock.settimeout(10)
            lead = sock.recv(1, socket.MSG_PEEK)
            if lead == b"\x16":
                with TLS.wrap_socket(sock, server_side=True) as wrapped:
                    self.finish_request(wrapped, addr)
            elif lead in (b"G", b"H"):
                # Plaintext loopback is also reachable over raw FRP. Only return a fixed redirect.
                sock.recv(8192)
                sock.sendall(
                    (
                        "HTTP/1.1 308 Permanent Redirect\r\nLocation: "
                        + ORIGIN
                        + "/\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                    ).encode()
                )
        except (ssl.SSLError, OSError):
            pass
        finally:
            self.shutdown_request(sock)

    def handle_error(self, *a):
        pass


def endpoint():
    global TLS
    TLS = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    TLS.minimum_version = ssl.TLSVersion.TLSv1_2
    TLS.verify_mode = ssl.CERT_REQUIRED
    TLS.load_cert_chain(CRED / "server.crt", CRED / "server.key")
    TLS.load_verify_locations(cafile=str(CRED / "gateway.crt"))
    return Endpoint(("127.0.0.1", int(os.environ.get("FANYU_REMOTE_PORT", "8790"))), Remote)

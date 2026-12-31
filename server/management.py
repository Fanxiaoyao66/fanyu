"""Authenticated single-household console. Never return stored credentials to clients."""

import collections, hashlib, json, os, re, secrets, socket, ipaddress, sys, threading, time
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import urlsplit
from settings import APP, PR, PREF, MEDIA, QUARK_FILE, HOSTS, DOWNLOADS
from shelf_server import Shelf, WEB
from shelf_sync import write
from shelf_wait import Reject

ADMIN = PR / "owner.json"
SESSIONS = PR / "sessions.json"
BOOT = PR / "setup.code"
DEFAULTS = dict(
    url="",
    user="",
    password="",
    tv="动漫",
    movies="动漫电影,电影",
    jfPath="/media/tv",
    jfMoviePath="",
    mediaManage=False,
    tvDir="tv",
    movieDir="movies",
    tmdb="",
    scan=False,
    download=False,
    refresh=False,
    kdocs=False,
    recommend=False,
)
PUBLIC = set(DEFAULTS) - {"password", "tmdb"}
COOKIE = "fanyu_session"
DAY = 86400


def read(path, default):
    return json.loads(path.read_bytes()) if path.is_file() else default


def password_hash(value, salt):
    return hashlib.scrypt(
        value.encode(), salt=bytes.fromhex(salt), n=32768, r=8, p=1, dklen=32, maxmem=67108864
    ).hex()


def same(a, b):
    return secrets.compare_digest(a.encode(), b.encode())


def clean_url(raw):
    raw = raw.strip().rstrip("/")
    if not raw:
        return ""
    try:
        u = urlsplit(raw)
        if (
            u.scheme not in ("http", "https")
            or not u.hostname
            or u.username is not None
            or u.password is not None
            or u.query
            or u.fragment
            or re.search(r"[\x00-\x20\\@#?]", raw)
            or (u.port is not None and not u.port)
        ):
            raise ValueError()
    except (ValueError, UnicodeError):
        raise Reject("请输入完整的 Jellyfin 地址，例如 http://jellyfin:8096")
    return raw


def check_host(url):
    u = urlsplit(url)
    try:
        addresses = socket.getaddrinfo(u.hostname, u.port or 80, type=socket.SOCK_STREAM)
    except (socket.gaierror, ValueError, UnicodeError):
        raise Reject("无法解析 Jellyfin 地址，请检查容器网络或 NAS 地址")
    for row in addresses:
        ip = ipaddress.ip_address(row[4][0])
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if (
            ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_unspecified
            or ip.is_reserved
        ):
            raise Reject("请填写 NAS 局域网 IP 或 Jellyfin 服务名，不能使用容器回环或链路本地地址")


def fields(old, values):
    if not isinstance(values, dict):
        raise Reject("请检查表单")
    out = old.copy()
    for name, base in DEFAULTS.items():
        if name not in values:
            continue
        v = values[name]
        if type(v) != type(base):
            raise Reject("表单格式不正确")
        if isinstance(v, str):
            if len(v) > 512 or re.search(r"[\x00-\x1f\x7f]", v):
                raise Reject("字段过长或含控制字符")
            if name != "password":
                v = v.strip()
            if name in ("password", "tmdb") and not v:
                continue
        out[name] = v
    out["url"] = clean_url(out["url"])
    if values.get("clearJellyfin") is True:
        out.update(url="", user="", password="", download=False, recommend=False, mediaManage=False)
    if values.get("clearTmdb") is True:
        out["tmdb"] = ""
    if (
        out["password"]
        and not values.get("password")
        and (out["url"], out["user"]) != (old["url"], old["user"])
    ):
        raise Reject("更改 Jellyfin 地址或账号时请重新填写密码")
    if out["url"] or out["user"] or out["password"]:
        if not all(out[k] for k in ("url", "user", "password", "tv")):
            raise Reject("请补全 Jellyfin 地址、账号、密码和剧集库")
    if out["tmdb"] and not re.fullmatch("[A-Za-z0-9_-]{16,128}", out["tmdb"]):
        raise Reject("请填写 TMDB API Key（v3）")
    if not out["jfPath"].startswith("/") or ".." in Path(out["jfPath"]).parts:
        raise Reject("请填写 Jellyfin 内的绝对路径")
    if out.get("jfMoviePath") and (
        not out["jfMoviePath"].startswith("/")
        or ".." in Path(out["jfMoviePath"]).parts
        or Path(out["jfMoviePath"]) == Path("/")
        or Path(out["jfMoviePath"]) == Path(out["jfPath"])
    ):
        raise Reject("请检查 Jellyfin 电影目录映射，不能与剧集相同")
    if out.get("mediaManage") and (not out["url"] or Path(out["jfPath"]) == Path("/")):
        raise Reject("启用媒体回收站前请先配置 Jellyfin 及媒体目录")
    for key in ("tvDir", "movieDir"):
        value = out[key]
        if not value or value.startswith((".", "-")) or re.search(r"[/\\:]", value):
            raise Reject("仅填写媒体挂载点下的一级目录名")
        if (MEDIA / value).is_symlink() or (MEDIA / value).resolve().parent != MEDIA:
            raise Reject("媒体子目录不能是链接")
    if out["tvDir"].casefold() == out["movieDir"].casefold():
        raise Reject("剧集和电影需要分开存放")
    return out


def test_jellyfin(conf):
    import requests

    url = conf["url"]
    if not url:
        raise Reject("请填写 Jellyfin 连接信息")
    check_host(url)
    headers = {
        "X-Emby-Authorization": 'MediaBrowser Client="Fanyu", Device="Settings", DeviceId="fanyu-test-'
        + secrets.token_hex(8)
        + '", Version="4"'
    }
    with requests.Session() as client:
        client.trust_env = False
        try:
            r = client.post(
                url + "/Users/AuthenticateByName",
                json={"Username": conf["user"], "Pw": conf["password"]},
                headers=headers,
                timeout=(4, 8),
                allow_redirects=False,
            )
            if r.status_code in (401, 403):
                raise Reject("Jellyfin 拒绝登录，请核对账号和密码")
            if r.status_code != 200:
                raise Reject("Jellyfin 地址不可用，请填写服务的最终地址")
            auth = r.json()
            headers["X-Emby-Token"] = auth["AccessToken"]
            r = client.get(
                url + "/Users/" + auth["User"]["Id"] + "/Views",
                headers=headers,
                timeout=(4, 8),
                allow_redirects=False,
            )
            if r.status_code != 200:
                raise Reject("无法读取 Jellyfin 媒体库")
            names = [i["Name"] for i in r.json()["Items"] if i.get("Name")][:100]
            return dict(message="已连接 Jellyfin，找到 %d 个媒体库" % len(names), libraries=names)
        except (requests.RequestException, KeyError, ValueError, TypeError):
            raise Reject("无法连接 Jellyfin，请检查地址、证书和容器网络")
        finally:
            if headers.get("X-Emby-Token"):
                try:
                    client.post(
                        url + "/Sessions/Logout", headers=headers, allow_redirects=False, timeout=4
                    )
                except requests.RequestException:
                    pass


def test_tmdb(conf):
    import requests

    if not conf["tmdb"]:
        raise Reject("请填写 TMDB API Key")
    try:
        r = requests.get(
            "https://api.themoviedb.org/3/configuration",
            params={"api_key": conf["tmdb"]},
            allow_redirects=False,
            timeout=(5, 10),
        )
        if r.status_code == 401:
            raise Reject("TMDB 密钥无效")
        if r.status_code == 200 and r.json().get("images"):
            return {"message": "TMDB 已连接，中文集标题可用"}
    except (requests.RequestException, ValueError, TypeError):
        pass
    raise Reject("TMDB 暂时无法访问，请检查网络或稍后重试")


class Manager:
    def __init__(self, state):
        from shelf_quark import QuarkSession
        from maintenance import Maintenance

        self.state = state
        self.lock = threading.RLock()
        self.attempts = collections.deque()
        self.quark = QuarkSession()
        self.jobs = Maintenance(self)
        self.restarting = False
        self.config = {**DEFAULTS, **read(PREF, {})}
        if not ADMIN.exists():
            if not BOOT.exists():
                with BOOT.open("x") as f:
                    f.write(secrets.token_hex(6))
            print("番屿首次设置码 / Fanyu setup code  " + BOOT.read_text().strip(), flush=True)
        if not QUARK_FILE.exists():
            write(QUARK_FILE, {"cookie": [""], "tasklist": []})

    def token(self, cookie):
        try:
            c = SimpleCookie(cookie)[COOKIE].value
            return hashlib.sha256(c.encode()).hexdigest()
        except Exception:
            return ""

    def logged(self, cookie):
        with self.lock:
            return ADMIN.exists() and read(SESSIONS, {}).get(self.token(cookie), 0) > time.time()

    def login(self, req):
        with self.lock:
            now = time.time()
            while self.attempts and self.attempts[0] < now - 60:
                self.attempts.popleft()
            if len(self.attempts) >= 10:
                raise Reject("尝试过多，请稍后重试")
            self.attempts.append(now)
            password = req.get("password")
            if not isinstance(password, str) or not 1 <= len(password) <= 128:
                raise Reject("请输入密码")
            fresh = not ADMIN.exists()
            if fresh:
                if req.get("op") != "setup" or not same(
                    BOOT.read_text().strip(), str(req.get("code", "")).strip()
                ):
                    raise Reject("首次设置码有误，请查看容器启动日志")
                if len(password) < 12:
                    raise Reject("管理密码至少 12 个字符")
                salt = secrets.token_hex(16)
                write(ADMIN, dict(salt=salt, digest=password_hash(password, salt)))
                BOOT.unlink(missing_ok=True)
            else:
                admin = read(ADMIN, {})
                if req.get("op") != "login" or not same(
                    admin["digest"], password_hash(password, admin["salt"])
                ):
                    raise Reject("密码错误，请重新输入")
            self.attempts.clear()
            sessions = {k: v for k, v in read(SESSIONS, {}).items() if v > now}
            while len(sessions) >= 20:
                del sessions[min(sessions, key=sessions.get)]
            token = secrets.token_urlsafe(32)
            sessions[hashlib.sha256(token.encode()).hexdigest()] = now + 7 * DAY
            write(SESSIONS, sessions)
            return token, fresh

    def logout(self, cookie):
        with self.lock:
            s = read(SESSIONS, {})
            s.pop(self.token(cookie), None)
            write(SESSIONS, s)

    def linked(self):
        return bool(read(QUARK_FILE, {"cookie": [""]})["cookie"][0])

    def summary(self):
        c = self.config
        status = self.quark.poll()
        if self.linked() and not status["incident"]:
            self.quark.status()
        return dict(
            values={k: c[k] for k in PUBLIC},
            hasPassword=bool(c["password"]),
            hasTmdb=bool(c["tmdb"]),
            hasQuark=self.linked(),
            quark=status,
            downloads=DOWNLOADS,
            maintenance=self.jobs.snapshot(),
            jellyfinTime=self.state.info.get("time", ""),
            jellyfinError=self.state.error,
            stats=self.state.info.get("stats", {}),
            titles=len(self.state.idx),
        )

    def dispatch(self, req):
        op = req.get("op")
        if self.restarting:
            raise Reject("设置正在应用，请稍后重试")
        if op == "state":
            return self.summary()
        if op == "testJellyfin":
            return test_jellyfin(fields(self.config, req.get("values")))
        if op == "testTmdb":
            return test_tmdb(fields(self.config, req.get("values")))
        if op in ("refresh", "series", "recommend", "retryScan", "kdocs"):
            return self.jobs.launch(op)
        if op == "sync":
            if not self.config["url"]:
                raise Reject("请先保存 Jellyfin 设置")
            self.state.pending.set()
            return dict(message="已请求同步")
        if op == "checkQuark":
            if not self.linked():
                raise Reject("请先扫码或保存 Cookie")
            self.quark.status(force=True)
            return dict(message="正在检查夸克登录")
        with self.lock:
            if op == "qr":
                return self.quark.poll(start=True)
            if op != "save":
                raise Reject("不支持此操作")
            values = req.get("values")
            c = fields(self.config, values)
            cookie = values.get("cookie", "")
            if (
                not isinstance(cookie, str)
                or len(cookie) > 12000
                or (cookie and (not re.fullmatch(r"[ -~]+", cookie) or "=" not in cookie))
            ):
                raise Reject("请粘贴单行夸克 Cookie")
            if values.get("clearQuark") is True:
                cookie = ""
                c.update(scan=False, download=False)
            elif not cookie:
                cookie = read(QUARK_FILE, {"cookie": [""]})["cookie"][0]
            if c["url"]:
                check_host(c["url"])
            if (c["scan"] or c["download"]) and not cookie:
                raise Reject("请先登录夸克")
            if c["download"] and not c["url"]:
                raise Reject("启用下载前请先配置 Jellyfin")
            if c["download"]:
                try:
                    for key in ("tvDir", "movieDir"):
                        target = MEDIA / c[key]
                        target.mkdir(exist_ok=True, parents=True)
                        if not os.access(target, os.W_OK):
                            raise OSError()
                except OSError:
                    raise Reject("媒体目录不可写，请核对挂载和权限")
            with self.state.mutex, self.quark.lock, self.jobs.lock:
                if (
                    self.restarting
                    or self.quark.running == "login"
                    or self.jobs.running
                    or any(
                        j.get("stage") in ("running", "queued")
                        for j in self.state.current["jobs"].values()
                    )
                ):
                    raise Reject("有任务或扫码正在进行，请在完成后保存")
                if self.config["url"] != c["url"] or self.config["user"] != c["user"]:
                    if self.state.current.get("waiting") or any(
                        j.get("auto") for j in self.state.current["jobs"].values()
                    ):
                        raise Reject("更换媒体库前请先停止追更和等源任务")
                    self.state.snapshot.unlink(missing_ok=True)
                    (PR / "picks.json").unlink(missing_ok=True)
                write(QUARK_FILE, dict(cookie=[cookie], tasklist=[]))
                write(PREF, c)
                self.restarting = True
                self.state.restarting = True
            return dict(message="已保存，正在重新连接", reload=True)


class ManagedShelf(Shelf):
    """Single session boundary for catalog, personal controls and administration."""

    def valid_host(self):
        hosts = self.headers.get_all("Host", [])
        if len(hosts) != 1 or not re.fullmatch(r"[a-zA-Z0-9.-]+(?::\d{1,5})?", hosts[0]):
            return False
        host = hosts[0].lower().split(":")[0]
        if host in HOSTS:
            return True
        try:
            ip = ipaddress.IPv4Address(host)
            return ip.is_private and not ip.is_link_local and not ip.is_unspecified
        except ValueError:
            return False

    def reply(
        self,
        code,
        data=None,
        *,
        location="",
        token=None,
        mime="application/json; charset=utf-8",
        head=False,
    ):
        self.close_connection = True
        buf = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        if location:
            self.send_header("Location", location)
        if token is not None:
            secure = "; Secure" if self.headers.get("Origin", "").startswith("https://") else ""
            self.send_header(
                "Set-Cookie",
                f"{COOKIE}={token}; HttpOnly; Path=/; SameSite=Strict; Max-Age={7 * DAY if token else 0}{secure}",
            )
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(buf)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'",
        )
        self.end_headers()
        if not head:
            self.wfile.write(buf)

    def local(self):
        for key, value in (
            ("Host", "localhost"),
            ("Origin", "http://localhost"),
            ("X-Shelf-Key", self.server.state.key),
        ):
            del self.headers[key]
            self.headers[key] = value

    def do_GET(self, head=False):
        path = self.path.partition("?")[0]
        if not self.valid_host():
            return self.reply(403, head=head)
        if path == "/healthz":
            return self.reply(200, {"ok": True}, head=head)
        mgr = self.server.manager
        logged = mgr.logged(self.headers.get("Cookie", ""))
        if path == "/auth/state":
            return self.reply(200, dict(setup=not ADMIN.exists(), logged=logged), head=head)
        if path in ("/login", "/settings", "/console.css", "/console.js"):
            if path == "/settings" and not logged:
                return self.reply(303, location="/login", head=head)
            if path == "/login" and logged:
                return self.reply(303, location="/", head=head)
            name = "console.html" if path in ("/login", "/settings") else path[1:]
            mime = {"html": "text/html", "js": "text/javascript", "css": "text/css"}[
                name.split(".")[-1]
            ]
            return self.reply(
                200, (APP / name).read_bytes(), mime=mime + "; charset=utf-8", head=head
            )
        if not logged:
            if path in ("/", "/index.html"):
                return self.reply(303, location="/login", head=head)
            return self.reply(401, head=head)
        if path == "/mode.js":
            return self.reply(200, b"window.FANYU_MANAGED=true;", mime="text/javascript", head=head)
        self.local()
        return super().do_GET(head)

    def do_POST(self):
        if (
            not self.valid_host()
            or self.headers.get_all("Origin", [])
            not in (["http://" + self.headers["Host"]], ["https://" + self.headers["Host"]])
            or self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin"
            or self.headers.get("Transfer-Encoding")
            or len(self.headers.get_all("Content-Length", [])) != 1
        ):
            return self.reply(403)
        mgr = self.server.manager
        cookie = self.headers.get("Cookie", "")
        if self.path != "/auth/login" and not mgr.logged(cookie):
            return self.reply(401, dict(error="请重新登录"))
        if self.path == "/auth/logout":
            mgr.logout(cookie)
            return self.reply(200, {}, token="")
        if self.headers.get("Content-Type") != "application/json":
            return self.reply(415)
        if self.path in ("/api/personal", "/api/player"):
            self.media_secure = self.headers["Origin"].startswith("https://")
            self.local()
            return super().do_POST()
        if self.path not in ("/auth/login", "/api/settings"):
            return self.reply(404)
        try:
            size = int(self.headers["Content-Length"])
            if not 0 < size <= 24576:
                return self.reply(413)
            req = json.loads(self.rfile.read(size))
            if not isinstance(req, dict):
                return self.reply(400)
            if self.path == "/auth/login":
                token, fresh = mgr.login(req)
                return self.reply(200, {"next": "/settings" if fresh else "/"}, token=token)
            data = mgr.dispatch(req)
            try:
                return self.reply(200, data)
            finally:
                if data.get("reload"):
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
        except Reject as e:
            return self.reply(409, dict(error=str(e)))
        except Exception:
            return self.reply(400, dict(error="操作失败，请检查配置和数据目录权限"))

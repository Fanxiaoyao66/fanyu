"""Fanyu's authenticated, private Jellyfin bridge. All media is resolved from the sync index."""

import time, threading, secrets, http.client, hashlib, re, json, math, contextlib
from http.cookies import SimpleCookie
from urllib.parse import urlencode, urlsplit, urljoin
import anime_reco as jf

device = "reco-fanyu-player"
T = 10000000


def dump(d):
    return json.dumps(d, separators=(",", ":"), ensure_ascii=False).encode()


def clock():
    return time.monotonic()


class Error(Exception):
    pass


def require(ok, why="播放请求无效"):
    if not ok:
        raise Error(why)


def checked(v, minimum=-1, maximum=100000):
    require(type(v) == int and minimum <= v <= maximum)
    return v


def valid_id(s):
    return isinstance(s, str) and re.fullmatch(r"[0-9a-fA-F]{32}", s)


class Library:
    """Private snapshot published atomically by the existing Jellyfin sync thread."""

    def __init__(self):
        self.data = {"uid": None, "items": {}}
        self.time = 0
        self.pending = None

    def publish(self, data, pending):
        self.pending = pending
        self.time = time.time_ns()
        self.data = data

    def get(self):
        return self.data


lib = Library()


class Jelly:
    def __init__(self):
        self.lock = threading.RLock()
        self.token = None

    def login(self, old=None):
        with self.lock:
            if not self.token or self.token == old:
                token, uid = jf.jf_auth(device="fanyu-player")
                require(uid == lib.get()["uid"], "媒体账户已变更，请重新同步")
                self.token = token
                self.uid = uid
            require(self.uid == lib.get()["uid"], "媒体账户已变更，请重新同步")
            return self.token

    def logout(self):
        if self.token:
            with contextlib.suppress(Exception):
                self.data("/Sessions/Logout", {}, "POST")
            self.token = None

    @contextlib.contextmanager
    def open(self, path, method="GET", body=None, rg=None, timeout=25):
        require(path.startswith("/") and not path.startswith("//"))
        u = urlsplit(jf.JF)
        for i in range(2):
            token = self.login()
            con = (
                http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
            )(u.hostname, u.port, timeout=timeout)
            try:
                headers = {
                    "X-Emby-Authorization": 'MediaBrowser Client="reco", Device="cron", DeviceId="'
                    + device
                    + '", Version="1.0"',
                    "X-Emby-Token": token,
                    "Accept-Encoding": "identity",
                }
                if body is not None:
                    headers["Content-Type"] = "application/json"
                if rg:
                    headers["Range"] = rg
                con.request(
                    method,
                    u.path.rstrip("/") + path,
                    dump(body) if body is not None else None,
                    headers,
                )
                with con.getresponse() as resp:
                    if resp.status == 401 and not i:
                        self.login(token)
                        continue
                    yield resp
                    return
            finally:
                con.close()

    def data(self, path, body=None, method="GET"):
        with self.open(path, method, body, timeout=10) as r:
            require(r.status in (200, 204), "Jellyfin 暂时无法处理此请求")
            b = r.read(6 * 1024**2)
            return json.loads(b) if b else {}

    def item(self, iid):
        self.login()
        return self.data(
            "/Users/"
            + self.uid
            + "/Items/"
            + iid
            + "?Fields=Chapters,MediaSources,MediaStreams&EnableImages=false"
        )

    def record(self, path, payload):
        return self.data("/Sessions/Playing" + path, payload, "POST")

    def kill(self, ps):
        with contextlib.suppress(Exception):
            self.data(
                "/Videos/ActiveEncodings?" + urlencode(dict(DeviceId=device, PlaySessionId=ps)),
                method="DELETE",
            )


jfapi = Jelly()


def wake():
    if lib.pending is not None:
        lib.pending.set()


def recent():
    # Keep the newest partial episode, or the next available episode after completion.
    out = []
    for k, v in lib.get()["items"].items():
        if not v["parts"]:
            continue
        parts = v["parts"]
        last = max(parts, key=lambda p: p["at"])
        if not last["at"]:
            continue
        nxt = last
        if last["done"] and not last["pos"]:
            nxt = next(
                (
                    p
                    for p in parts[parts.index(last) + 1 :]
                    if not p["done"] and p["id"] != last["id"]
                ),
                None,
            )
        if not nxt or not nxt["pos"] and not last["done"]:
            continue
        out.append(
            dict(
                k=k,
                title=v["title"],
                ep=nxt["ep"],
                sn=nxt["sn"],
                pos=int(nxt["pos"] / T),
                duration=int(nxt["duration"] / T),
                at=last["at"],
            )
        )
    out.sort(key=lambda x: x["at"], reverse=True)
    return dict(recent=out[:18], stamp=lib.time)


def select(req):
    k = req.get("k")
    ep = checked(req.get("ep", -1))
    sn = checked(req.get("sn", -1))
    require(isinstance(k, str) and len(k) <= 48)
    row = lib.get()["items"].get(k)
    require(row and row["parts"], "本集尚未被 Jellyfin 索引，请刷新后重试")
    parts = row["parts"]
    if ep < 0:
        resumes = [p for p in parts if p["pos"] > 0]
        pick = (
            max(resumes, key=lambda p: p["at"])
            if resumes
            else next((p for p in parts if not p["done"]), parts[0])
        )
    else:
        pick = next((p for p in parts if p["ep"] == ep and (sn < 0 or p["sn"] == sn)), None)
    require(pick and valid_id(pick["id"]), "没有匹配到这个分集")
    return row, pick


def short(x):
    return re.sub(r"[\x00-\x1f]", " ", str(x or ""))[:120]


def info(req):
    row, p = select(req)
    iid = p["id"]
    it = jfapi.item(iid)
    require(
        it.get("Id") == iid
        and it["Type"] in ("Movie", "Episode")
        and it.get("PlayAccess", "Full") == "Full",
        "当前没有播放权限",
    )
    sources = [
        s for s in it.get("MediaSources", []) if s.get("Protocol") == "File" and valid_id(s["Id"])
    ]
    require(sources, "未找到可用的本地媒体")
    src = sources[0]
    tracks = src["MediaStreams"]
    video = next(x for x in tracks if x["Type"] == "Video")

    def options(kind):
        result = []
        for x in tracks:
            if x["Type"] != kind:
                continue
            codec = x.get("Codec", "").lower()
            label = short(x.get("DisplayTitle") or x.get("Title") or x.get("Language") or codec)
            result.append(
                dict(
                    index=x["Index"],
                    codec=codec,
                    name=label,
                    external=bool(x.get("IsExternal")),
                    forced=bool(x.get("IsForced")),
                    title=short(x.get("Title")),
                    lang=short(x.get("Language")),
                    default=bool(x.get("IsDefault")),
                    text=bool(
                        x.get(
                            "IsTextSubtitleStream",
                            codec in ("ass", "ssa", "subrip", "srt", "webvtt", "vtt", "mov_text"),
                        )
                    ),
                )
            )
        return result

    subtitles = options("Subtitle")
    audio = options("Audio")
    seg = []
    try:
        for x in jfapi.data("/MediaSegments/" + iid).get("Items", []):
            if (
                x.get("Type") in ("Intro", "Outro", "Recap", "Preview")
                and x["EndTicks"] > x["StartTicks"]
            ):
                seg.append(dict(type=x["Type"], start=x["StartTicks"] / T, end=x["EndTicks"] / T))
    except Exception:
        pass
    for a, b in zip(it.get("Chapters", []), it.get("Chapters", [])[1:]):
        label = str(a.get("Name", "")).strip()
        m = re.match(
            r"(?i)^(OP|ED|intro|outro|opening|ending|片头|片尾|オープニング|エンディング)(?:\b|\d| |$)",
            label,
        )
        if not m:
            continue
        kind = (
            "Intro"
            if m.group(1).lower() in ("op", "intro", "opening", "片头", "オープニング")
            else "Outro"
        )
        start = a.get("StartPositionTicks", 0) / T
        end = b.get("StartPositionTicks", 0) / T
        if 5 <= end - start <= 240 and not any(q["type"] == kind for q in seg):
            seg.append(dict(type=kind, start=start, end=end))
    meta = dict(
        k=req["k"],
        title=short(row["title"]),
        ep=p["ep"],
        sn=p["sn"],
        episode=short(p["title"]),
        movie=row["movie"],
        duration=(it.get("RunTimeTicks") or p["duration"]) / T,
        pos=(it.get("UserData", {}).get("PlaybackPositionTicks") or 0) / T,
        codec=video.get("Codec", "").lower(),
        height=video.get("Height"),
        width=video.get("Width"),
        depth=video.get("BitDepth"),
        container=src.get("Container", ""),
        audio=audio,
        subs=subtitles,
        defaultAudio=src.get("DefaultAudioStreamIndex"),
        defaultSub=src.get("DefaultSubtitleStreamIndex"),
        segments=seg,
        link="web/#/details?id="
        + iid
        + ("&serverId=" + it["ServerId"] if valid_id(it.get("ServerId")) else ""),
        parts=[
            dict(
                ep=x["ep"],
                sn=x["sn"],
                title=short(x["title"]),
                done=x["done"],
                pos=round(x["pos"] / T),
                duration=round(x["duration"] / T),
                same=x["id"] == iid,
            )
            for x in row["parts"]
        ],
    )
    return meta, iid, src


def choose(meta, iid, src, req):
    q = req.get("quality", "auto")
    require(q in ("auto", "original", "1080", "720", "480", "safe", "economy"))
    a = checked(req.get("audio", -1))
    si = checked(req.get("sub", -1))
    at = next((t for t in meta["audio"] if t["index"] == a), None)
    if a < 0:
        at = next((t for t in meta["audio"] if t["index"] == meta["defaultAudio"]), None) or next(
            iter(meta["audio"]), None
        )
    require(a < 0 or at)
    st = next((t for t in meta["subs"] if t["index"] == si), None)
    require(si == -1 or st)
    burn = st and (not st["text"] or req.get("burn") is True)
    hevc = meta["codec"] == "hevc" and req.get("hevc") is True
    compatible = hevc or meta["codec"] == "h264" and (meta["depth"] or 8) <= 8
    copy = q in ("auto", "original") and compatible and not burn
    direct = (
        copy
        and meta["container"].split(",")[0] in ("mp4", "m4v", "mov")
        and (not at or at["codec"] in ("aac", "mp3") and at == meta["audio"][0])
        and src.get("SupportsDirectPlay", True)
    )
    ps = secrets.token_hex(16)
    if direct and req.get("segments") is not True:
        mode = "DirectPlay"
        path = (
            "/Videos/"
            + iid
            + "/stream.mp4?"
            + urlencode(
                dict(Static="true", MediaSourceId=src["Id"], PlaySessionId=ps, DeviceId=device)
            )
        )
    else:
        mode = "DirectStream" if copy else "Transcode"
        require(
            src.get("SupportsTranscoding", True) or copy and src.get("SupportsDirectStream", True),
            "Jellyfin 未允许转码",
        )
        height, rate = {
            "480": (480, 1600000),
            "720": (720, 3800000),
            "1080": (1080, 8200000),
            "safe": (720, 4200000),
            "original": (2160, 22000000),
        }.get(q, (1080, 10000000))
        limited = q == "economy"
        if limited:
            height, rate = 480, 880000
        par = dict(
            MediaSourceId=src["Id"],
            PlaySessionId=ps,
            DeviceId=device,
            VideoCodec="hevc" if copy and hevc else "h264",
            AudioCodec="aac",
            SegmentContainer="mp4" if copy and hevc else "ts",
            VideoBitRate=120000000 if copy else rate,
            AudioBitRate=(96000 if q == "economy" else 128000) if limited else 192000,
            TranscodingMaxAudioChannels=2,
            MaxAudioChannels=2,
            EnableAutoStreamCopy="true" if copy else "false",
            AllowVideoStreamCopy="true" if copy else "false",
            AllowAudioStreamCopy="false" if limited else "true",
            BreakOnNonKeyFrames="false",
            SegmentLength=4,
            MinSegments=1,
            RequireAvc="false",
        )
        if not copy:
            par.update(MaxWidth=int(height * 16 / 9), MaxHeight=height, RequireAvc="true")
        if at:
            par["AudioStreamIndex"] = at["index"]
        if burn:
            par.update(SubtitleStreamIndex=si, SubtitleMethod="Encode")
        path = "/Videos/" + iid + "/master.m3u8?" + urlencode(par)
    return mode, path, ps, at, st, burn


SESSIONS = {}
LOCK = threading.RLock()


class Playback:
    def __init__(self, req):
        self.meta, self.iid, self.src = info(req)
        self.stamp = clock()
        self.created = clock()
        self.sid = secrets.token_hex(16)
        self.proof = secrets.token_hex(24)
        self.traffic = 0
        self.meter = threading.Lock()
        self.lock = threading.RLock()
        self.closed = False
        self.started = False
        self.seq = -1
        self.ps = None
        self.assets = {}
        self.position = self.meta["pos"]
        self.changed = 0
        self.paused = False

    def configure(self, req):
        with self.lock:
            require(not self.closed)
            mode, path, ps, a, s, burn = choose(self.meta, self.iid, self.src, req)
            if self.ps:
                if self.mode != "DirectPlay":
                    jfapi.kill(self.ps)
            self.ps = ps
            self.mode = mode
            self.audio = a["index"] if a else None
            self.sub = s["index"] if s else -1
            self.stamp = clock()
            self.assets = {}
            url = self.add(path, "video.mp4" if mode == "DirectPlay" else "master.m3u8")
            # The browser can switch or retry text tracks without interrupting playback.
            # Only expose opaque, session-bound addresses for this source's published tracks.
            captions = {}
            if not burn:
                for track in self.meta["subs"]:
                    index = track["index"]
                    if not track["text"] or type(index) != int or index < 0:
                        continue
                    formats = ("ass", "vtt") if track["codec"] in ("ass", "ssa") else ("vtt",)
                    root = (
                        "/Videos/"
                        + self.iid
                        + "/"
                        + self.src["Id"]
                        + "/Subtitles/"
                        + str(index)
                        + "/Stream."
                    )
                    captions[index] = {
                        fmt: self.add(root + fmt, "sub" + str(index) + "." + fmt) for fmt in formats
                    }
            self.text_tracks = set(captions)
            fmt = next(iter(captions.get(self.sub, {})), "")
            suburl = captions.get(self.sub, {}).get(fmt, "")
            return dict(
                url=url,
                mode=mode,
                subUrl=suburl,
                fmt=fmt,
                burn=bool(burn),
                ps=ps,
                audio=self.audio,
                sub=self.sub,
                captions=captions,
            )

    def add(self, path, label):
        key = self.ps[:12] + "-" + label
        self.assets[key] = path
        return "/play/" + self.sid + "/" + key

    def playlist(self, original, raw, ps):
        require(raw.startswith(b"#EXTM3U") and len(raw) < 8 * 1024**2)

        def relay(part):
            target = urljoin(original, part)
            u = urlsplit(target)
            require(
                not u.netloc
                and not u.scheme
                and u.path.lower().startswith("/videos/" + self.iid.lower() + "/")
            )
            name = u.path.split("/")[-1]
            require(re.fullmatch(r"[A-Za-z0-9_-]{1,46}\.(?:m3u8|ts|mp4|m4s|m4a|aac)", name, re.I))
            return self.add(
                target, hashlib.sha256(target.encode()).hexdigest()[:24] + "." + name.split(".")[-1]
            )

        lines = []
        with self.lock:
            require(ps == self.ps and not self.closed)
            for line in raw.decode().splitlines():
                if line.startswith("#"):
                    line = re.sub(r'URI="([^"]+)"', lambda m: 'URI="' + relay(m[1]) + '"', line)
                elif line.strip():
                    line = relay(line.strip())
                lines.append(line)
        return ("\n".join(lines) + "\n").encode()

    def payload(self):
        out = dict(
            ItemId=self.iid,
            MediaSourceId=self.src["Id"],
            PlaySessionId=self.ps,
            PositionTicks=round(self.position * T),
            IsPaused=self.paused,
            CanSeek=True,
            PlayMethod=self.mode,
            SubtitleStreamIndex=self.sub,
            PlaybackRate=self.rate,
        )
        if self.audio is not None:
            out["AudioStreamIndex"] = self.audio
        return out

    def event(self, req):
        with self.lock:
            require(self.ps is not None)
            seq = checked(req["seq"], 0, 10**9)
            if self.closed or seq <= self.seq or req.get("ps") != self.ps:
                return {"ignored": True}
            typ = req["event"]
            require(typ in ("start", "progress", "pause", "stop", "ended"))
            pos = req["pos"]
            require(
                type(pos) in (float, int)
                and math.isfinite(pos)
                and 0 <= pos <= max(86400, self.meta["duration"] + 300)
            )
            self.position = min(pos, self.meta["duration"] or pos)
            self.paused = typ == "pause" or req.get("paused") is True
            idx = req.get("textSub")
            if self.text_tracks and type(idx) == int and (idx == -1 or idx in self.text_tracks):
                self.sub = idx
            self.rate = req.get("rate", 1)
            require(type(self.rate) in (float, int) and 0.2 <= self.rate <= 4)
            self.stamp = clock()
            if typ in ("stop", "ended"):
                if (
                    typ == "ended"
                    and self.started
                    and self.meta["duration"]
                    and abs(self.position - self.meta["duration"]) < 15
                ):
                    self.position = self.meta["duration"]
                self.close()
            else:
                if not self.started:
                    jfapi.record("", self.payload())
                    self.started = True
                else:
                    jfapi.record("/Progress", self.payload())
                if typ == "pause" and clock() - self.changed > 10:
                    self.changed = clock()
                    wake()
            self.seq = seq
            return dict(ok=True)

    def close(self):
        with self.lock:
            if self.closed:
                return
            if self.started:
                jfapi.record("/Stopped", self.payload())
                wake()
            self.closed = True
            if self.ps and self.mode != "DirectPlay":
                threading.Thread(target=jfapi.kill, args=(self.ps,), daemon=True).start()
            with LOCK:
                SESSIONS.pop(self.sid, None)


def lookup(sid):
    require(valid_id(sid))
    with LOCK:
        s = SESSIONS.get(sid)
    require(s and not s.closed, "播放已过期，请重新打开本集")
    return s


# Only resolve opaque local movie/series keys from the signed-in Jellyfin index.
# The browser never provides a Jellyfin item ID or an upstream URL.
def library_image(req):
    k = req.get("k")
    require(isinstance(k, str) and re.fullmatch(r"[ms][a-f0-9]{18}", k))
    row = lib.get()["items"].get(k)
    require(row and row.get("parts"))
    iid = row["parts"][0]["id"]
    require(valid_id(iid))
    if not row.get("movie"):
        jfapi.login()
        episode = jfapi.data("/Users/" + jfapi.uid + "/Items/" + iid + "?EnableImages=false")
        require(episode.get("Id") == iid and episode.get("Type") == "Episode")
        iid = episode.get("SeriesId")
        require(valid_id(iid))
    require(hashlib.sha256(iid.encode()).hexdigest()[:18] == k[1:])
    with jfapi.open(
        "/Items/" + iid + "/Images/Primary?maxWidth=360&maxHeight=540&quality=85&format=Jpg",
        timeout=6,
    ) as res:
        if res.status != 200:
            return None
        raw = res.read(650001)
        if len(raw) <= 650000 and raw.startswith(b"\xff\xd8\xff"):
            return raw
    return None


def control(req):
    require(type(req) == dict)
    act = req["action"]
    if act == "recent":
        return recent(), None
    if act == "info":
        with LOCK:
            require(len(SESSIONS) < 24, "播放窗口过多，请先关闭其他页面")
        s = Playback(req)
        with LOCK:
            require(len(SESSIONS) < 24, "播放窗口过多，请先关闭其他页面")
            SESSIONS[s.sid] = s
        return dict(**s.meta, sid=s.sid), s
    if act == "link":
        _, pick = select(req)
        return {"link": "web/#/details?id=" + pick["id"]}, None
    if act == "mark":
        require(
            type(req.get("done")) is bool and req.get("confirm") is True and req.get("ep", -1) >= 0
        )
        _, pick = select(req)
        with LOCK:
            require(
                not any(t.iid == pick["id"] and t.started for t in SESSIONS.values()),
                "请先退出本集播放",
            )
        jfapi.login()
        jfapi.data(
            "/Users/" + jfapi.uid + "/PlayedItems/" + pick["id"],
            method="POST" if req["done"] else "DELETE",
        )
        wake()
        return dict(ok=True), None
    s = lookup(req["sid"])
    if act == "usage":
        return dict(bytes=s.traffic), None
    if act == "stream":
        return s.configure(req), s
    if act == "event":
        return dict(s.event(req), bytes=s.traffic), None
    if act == "alive":
        s.stamp = clock()
        return dict(ok=True), None
    if act == "close":
        s.close()
        return dict(ok=True, bytes=s.traffic), None
    raise Error("未支持的播放操作")


limit = threading.BoundedSemaphore(16)


class Media:
    """Handle requests after the regular origin, host and login checks."""

    def __init__(self, http):
        self.http = http
        self.headers = http.headers
        self.command = http.command
        self.path = http.path
        self.rfile = http.rfile
        self.wfile = http.wfile
        self.sent = False
        self.http.close_connection = True

    def end_headers(self):
        self.http.send_header("Connection", "close")
        self.http.send_header("Cache-Control", "private, no-store")
        self.http.send_header("X-Content-Type-Options", "nosniff")
        self.http.send_header("Referrer-Policy", "no-referrer")
        self.http.end_headers()

    def cookie(self, sid, proof):
        secure = "; Secure" if getattr(self.http, "media_secure", False) else ""
        self.http.send_header(
            "Set-Cookie",
            f"fy_media={proof}; Path=/play/{sid}/; HttpOnly; SameSite=Strict; Max-Age={28800 if proof else 0}{secure}",
        )

    def reply(self, status, body, mime="application/json; charset=utf-8", session=None):
        self.sent = True
        if not isinstance(body, bytes):
            body = dump(body)
        self.http.send_response(status)
        if session:
            self.cookie(session.sid, session.proof)
        if getattr(self, "expired", None):
            self.cookie(self.expired, "")
        self.http.send_header("Content-Type", mime)
        self.http.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_POST(self):
        if not secrets.compare_digest(
            self.headers.get("X-Shelf-Key", "").encode(), self.http.server.state.key.encode()
        ):
            return self.reply(401, dict(error="请重新连接番屿"))
        try:
            require(len(self.headers.get_all("Content-Length", [])) == 1)
            size = int(self.headers["Content-Length"])
            require(0 < size <= 2400)
            req = json.loads(self.rfile.read(size))
            if isinstance(req, dict) and req.get("action") == "libraryImage":
                image = library_image(req)
                return (
                    self.reply(200, image, "image/jpeg")
                    if image
                    else self.reply(404, dict(error="无可用封面"))
                )
            value, s = control(req)
            if req.get("action") == "close" or (
                req.get("action") == "event"
                and req.get("event") in ("stop", "ended")
                and not value.get("ignored")
            ):
                self.expired = req["sid"]
            return self.reply(200, value, session=s)
        except Error as e:
            return self.reply(409, dict(error=str(e)))
        except (KeyError, TypeError, ValueError):
            return self.reply(400, dict(error="无效的播放参数"))
        except Exception as e:
            print("player api", type(e).__name__, flush=True)
            if not self.sent:
                return self.reply(503, dict(error="Jellyfin 连接失败，请稍后重试"))

    def do_GET(self):
        if self.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
            return self.reply(403, {})
        if not limit.acquire(False):
            return self.reply(429, {})
        try:
            m = re.fullmatch(r"/play/([a-f0-9]{32})/([a-zA-Z0-9._-]{1,64})", self.path)
            if not m:
                return self.reply(404, {})
            s = lookup(m[1])
            key = m[2]
            jar = SimpleCookie()
            jar.load(self.headers.get("Cookie", ""))
            if "fy_media" not in jar or not secrets.compare_digest(
                s.proof.encode(), jar["fy_media"].value.encode()
            ):
                return self.reply(401, {})
            with s.lock:
                path = s.assets.get(key)
                ps = s.ps
                if not path:
                    return self.reply(404, {})
            ext = key.rsplit(".", 1)[-1]
            playlist = ext == "m3u8"
            rg = self.headers.get("Range") if not playlist else None
            if rg and not re.fullmatch(r"bytes=\d{0,16}-\d{0,16}", rg):
                return self.reply(416, {})
            with jfapi.open(path, "GET" if playlist else self.command, rg=rg) as r:
                if r.status not in (200, 206):
                    print("media upstream", ext, r.status, flush=True)
                    return self.reply(r.status if r.status in (404, 416, 429) else 502, {})
                meter = self.command != "HEAD"
                if playlist:
                    manifest = s.playlist(path, r.read(8 * 1024**2), ps)
                    self.reply(200, manifest, "application/vnd.apple.mpegurl")
                    if meter:
                        with s.meter:
                            s.traffic += len(manifest)
                    return
                self.sent = True
                self.http.send_response(r.status)
                for name in ("Content-Length", "Content-Range", "Accept-Ranges"):
                    if r.getheader(name) is not None:
                        self.http.send_header(name, r.getheader(name))
                self.http.send_header(
                    "Content-Type",
                    {
                        "mp4": "video/mp4",
                        "ts": "video/mp2t",
                        "m4s": "video/iso.segment",
                        "vtt": "text/vtt; charset=utf-8",
                        "ass": "text/plain; charset=utf-8",
                        "aac": "audio/aac",
                        "m4a": "audio/mp4",
                    }.get(ext, "application/octet-stream"),
                )
                self.end_headers()
                if self.command != "HEAD":
                    while ps == s.ps and not s.closed:
                        b = r.read1(131072)
                        if not b:
                            break
                        self.wfile.write(b)
                        if meter:
                            with s.meter:
                                s.traffic += len(b)
        except Error:
            if not self.sent:
                self.reply(410, {})
        except Exception as e:
            if not self.sent:
                print("player media", type(e).__name__, flush=True)
                self.reply(502, {})
        finally:
            limit.release()


def expire():
    while True:
        time.sleep(15)
        with LOCK:
            old = [
                s
                for s in SESSIONS.values()
                if clock() - s.stamp > (125 if s.started else 300) or clock() - s.created > 28500
            ]
        for s in old:
            try:
                s.close()
            except Exception:
                if clock() - s.stamp > 600:
                    with LOCK:
                        SESSIONS.pop(s.sid, None)


def shutdown():
    with LOCK:
        current = list(SESSIONS.values())
    for session in current:
        with contextlib.suppress(Exception):
            session.close()
    jfapi.logout()

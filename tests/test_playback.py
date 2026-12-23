"""An isolated Jellyfin fixture. No network accounts or real viewing activity."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import secrets
import threading
import time
from urllib.parse import urlsplit, parse_qs
from test_managed import ManagedServer


class Jellyfin(BaseHTTPRequestHandler):
    sample = b"fake video"
    movie = "1" * 32
    show = "2" * 32
    episodes = ["3" * 32, "4" * 32]

    def log_message(self, *args):
        pass

    def respond(self, value, status=200, **headers):
        raw = value if isinstance(value, bytes) else json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(raw)))
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        if self.path == "/Users/AuthenticateByName":
            return self.respond({"AccessToken": self.server.token, "User": {"Id": "test"}})
        if self.headers.get("X-Emby-Token") != self.server.token:
            return self.respond({}, 401)
        self.server.events.append((self.path, body))
        self.respond({})

    def do_DELETE(self):
        self.respond({})

    def do_GET(self):
        if self.headers.get("X-Emby-Token") != self.server.token:
            return self.respond({}, 401)
        url = urlsplit(self.path)
        path = url.path
        query = parse_qs(url.query)
        if path == "/Users/test/Views":
            return self.respond(
                {"Items": [dict(Name="Films", Id="movies"), dict(Name="TV", Id="shows")]}
            )
        if path == "/Users/test/Items":
            kind = query["IncludeItemTypes"][0]
            items = {
                "Movie": [dict(Name="Test film", Id=self.movie)],
                "Series": [dict(Name="Test series", Id=self.show)],
                "Episode": [
                    dict(
                        Name=f"Test {i + 1}",
                        Id=k,
                        SeriesId=self.show,
                        IndexNumber=i + 1,
                        ParentIndexNumber=1,
                        RunTimeTicks=200000000,
                        UserData={
                            "PlaybackPositionTicks": 10000000 * i,
                            "LastPlayedDate": "2024-01-02" if i else "",
                        },
                    )
                    for i, k in enumerate(self.episodes)
                ],
            }[kind]
            return self.respond(dict(Items=items, TotalRecordCount=len(items)))
        if path.startswith("/Users/test/Items/"):
            k = path.split("/")[-1]
            tracks = [
                dict(Type="Video", Index=0, Codec="h264"),
                dict(Type="Audio", Index=1, Codec="aac"),
                dict(
                    Type="Subtitle", Index=2, Codec="ass", Language="chi", IsTextSubtitleStream=True
                ),
            ]
            src = dict(Id=k, Protocol="File", Container="mp4", MediaStreams=tracks)
            return self.respond(
                dict(
                    Id=k,
                    Type="Movie" if k == self.movie else "Episode",
                    SeriesId=self.show,
                    MediaSources=[src],
                    RunTimeTicks=200000000,
                )
            )
        if path.startswith("/Items/") and path.endswith("/Images/Primary"):
            return self.respond(b"\xff\xd8\xfftest")
        if path.endswith("/stream.mp4"):
            rg = self.headers.get("Range")
            if rg:
                a, b = rg[6:].split("-")
                a = int(a or 0)
                b = int(b or len(self.sample) - 1)
                return self.respond(
                    self.sample[a : b + 1],
                    206,
                    **{"Content-Range": f"bytes {a}-{b}/{len(self.sample)}"},
                )
            return self.respond(self.sample)
        if path.endswith("/master.m3u8"):
            return self.respond(b"#EXTM3U\n#EXTINF:4,\nsegment.ts?private=test\n")
        if path.endswith("/segment.ts"):
            return self.respond(b"test segment")
        if path.endswith("Stream.vtt"):
            return self.respond(b"WEBVTT\n\n")
        self.respond({})


class PlaybackTests(ManagedServer):
    @classmethod
    def integrations(cls):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Jellyfin)
        server.events = []
        server.token = secrets.token_hex(8)
        cls.upstream = server
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return dict(
            JELLYFIN_URL=f"http://127.0.0.1:{server.server_port}",
            JELLYFIN_USER="test",
            JELLYFIN_PASSWORD=secrets.token_urlsafe(20),
            JELLYFIN_TV="TV",
            JELLYFIN_MOVIES="Films",
        )

    def test_playback(self):
        setup = dict(
            op="setup",
            password=secrets.token_urlsafe(20),
            code=(self.private / "setup.code").read_text(),
        )
        _, header = self.call("/auth/login", 200, setup)
        cookie = header.split(";")[0]

        def player(action, **params):
            raw, headers = self.call("/api/player", 200, dict(action=action, **params), cookie)
            self.assertNotIn(self.upstream.token.encode(), raw)
            return json.loads(raw), headers

        for _ in range(50):
            raw, _ = self.call("/api/personal", 200, dict(action="status"), cookie)
            library = json.loads(raw)["library"]
            if library:
                break
            time.sleep(0.1)
        self.assertEqual(len(library), 2)
        self.assertNotIn(Jellyfin.episodes[0].encode(), raw)
        series = next(k for k in library if k.startswith("s"))
        movie = next(k for k in library if k.startswith("m"))
        self.assertEqual(player("recent")[0]["recent"][0]["ep"], 2)
        self.call("/api/player", 409, dict(action="libraryImage", k="missing"), cookie)
        for key in (movie, series):
            self.call("/api/player", 200, dict(action="libraryImage", k=key), cookie)
        meta, header = player("info", k=series)
        self.assertEqual((meta["sn"], meta["ep"]), (1, 2))
        self.assertIn("HttpOnly", header)
        sid = meta["sid"]
        media = cookie + "; " + header.split(";")[0]
        stream, _ = player("stream", sid=sid)
        self.assertEqual(stream["mode"], "DirectPlay")
        self.call(stream["url"], 401, cookie=cookie)
        self.call(stream["url"], 401, cookie=header.split(";")[0])
        part, _ = self.call(stream["url"], 206, cookie=media, Range="bytes=0-3")
        self.assertEqual(part, Jellyfin.sample[:4])
        self.call(stream["captions"]["2"]["vtt"], 200, cookie=media)
        self.assertGreater(player("usage", sid=sid)[0]["bytes"], 0)
        hls, _ = player("stream", sid=sid, quality="economy")
        self.call(stream["url"], 404, cookie=media)
        body, _ = self.call(hls["url"], 200, cookie=media)
        self.assertNotIn(b"private", body)
        segment = body.decode().splitlines()[-1]
        self.assertEqual(self.call(segment, 200, cookie=media)[0], b"test segment")
        for i, event in enumerate(("start", "progress", "stop")):
            player("event", sid=sid, ps=hls["ps"], seq=i, event=event, pos=i + 1)
        self.assertEqual(self.upstream.events[-1][0], "/Sessions/Playing/Stopped")
        self.assertEqual(self.upstream.events[-1][1]["PositionTicks"], 30000000)
        self.call(hls["url"], 410, cookie=media)
        # Let the post-playback sync finish before tearing down the fake server.
        for _ in range(50):
            raw, _ = self.call("/api/personal", 200, dict(action="status"), cookie)
            if not json.loads(raw)["busy"]:
                break
            time.sleep(0.1)
        self.assertFalse(json.loads(raw)["busy"])

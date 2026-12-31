"""Exercise film publication against a scratch library, with no cloud or media operations."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock


@unittest.skipUnless(sys.version_info >= (3, 11), "Managed Docker runtime")
class MovieRepublishTests(unittest.TestCase):
    def test_republish_in_existing_movie_folder(self):
        # Isolate settings, Linux-only locks and the synthetic transfer worker.
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("FANYU_", "JELLYFIN_", "TMDB_"))
        }
        with tempfile.TemporaryDirectory() as home:
            env["FANYU_HOME"] = home
            subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-S",
                    "-X",
                    "utf8",
                    str(Path(__file__).resolve()),
                    "--fixture",
                ],
                env=env,
                cwd=home,
                check=True,
                timeout=30,
            )


def exercise():
    root = Path.cwd().resolve()
    assert root == Path(os.environ["FANYU_HOME"]).resolve()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
    sys.modules["fcntl"] = Mock()
    import quark_worker as worker
    import shelf_jobs as jobs
    import shelf_pipeline as pipeline
    import shelf_source as source
    import shelf_sync as sync
    from shelf_autodl import film_choice
    from shelf_links import ref

    movies = root / "scratch-movies"
    jobs.MOV = pipeline.MOV = source.MOV = sync.MOV = movies
    jobs.DOWNLOADS = True
    for directory in (movies, jobs.PR, pipeline.BASE / "cache"):
        assert directory.is_relative_to(root)
        directory.mkdir(parents=True)
    pipeline.shutil.disk_usage = Mock(return_value=Mock(free=10**12))
    pipeline.tr.atomic = Mock()
    pipeline.tr.metric = Mock()

    link = "https://pan.quark.cn/s/" + "TEST00000004"
    release = "Synthetic film"
    video = {"fid": "selected", "name": "Feature 2160p.mkv", "size": 50_000_000, "kind": "video"}
    folder = {"fid": "release", "path": release, "files": [video]}
    fp = ref(f"{release}\0{video['name']}\0{video['size']}")
    source.inspect_link = Mock(
        return_value={"scan_complete": True, "folders": [folder], "subtitles": []}
    )

    def api(action, *args, **kwargs):
        if action == "shelf-pick":
            assert kwargs["body"] == {
                "link": link,
                "folder": "release",
                "files": [["selected", video["name"], video["size"]]],
            }
            return {"selected": {"fid": "saved", "size": video["size"]}}
        if action == "urls":
            assert args == ("saved",)
            return {"urls": {"saved": "offline"}, "cookie": ""}
        raise AssertionError(action)

    def publish(stage, dest):
        assert dest.is_relative_to(movies)
        # The real Linux worker uses an atomic no-clobber operation.
        with dest.open("xb") as out:
            out.write(stage.read_bytes())
        stage.unlink()

    def scenario(key, existing="", competing=""):
        title = f"测试影片 {key}"
        work = {
            "id": key,
            "n": title,
            "year": "2024",
            "movie": True,
            "fmt": "MOVIE",
            "ep": 1,
            "season": 0,
            "tid": str(key),
            "conf": 1,
            "verifiedExtra": True,
            "ids": [None, None, None, f"movie/{key}"],
            "proof": {ref(link): {fp: 1}},
            "candidates": [{"name": title, "quark": link}],
        }
        name = title + " (2024)"
        directory = movies / name
        directory.mkdir()
        dest = directory / (name + ".mkv")
        sidecars = ["movie.nfo", "poster.jpg", name + ".zh.ass", ".fanyu-" + "b" * 24 + ".trash"]
        if existing:
            sidecars.append(existing)
        originals = {}
        for filename in sidecars:
            path = directory / filename
            payload = ("preserve " + filename).encode("utf-8")
            path.write_bytes(payload)
            originals[path] = (payload, path.stat().st_mtime_ns)

        # Rechecking a historical failure must neither submit it nor rewrite its status.
        state = sync.State.__new__(sync.State)
        k = str(key)
        previous = dict(
            stage="conflict",
            dest=hashlib.sha256(json.dumps((name, None)).encode()).hexdigest(),
            linkhash=hashlib.sha256(link.encode()).hexdigest(),
        )
        state.current = {"jobs": {k: previous}}
        state.error = ""
        state.ready = Mock()
        state.info = dict(library={}, blocked={}, time=1, following=[])
        state.idx = {k: work}
        state.previews = {}
        response = {k: {"stage": "conflict"}}
        check = state.movie_checks(response)[k]
        assert check["status"] == ("video" if existing else "ready")
        assert response[k]["stage"] == "conflict"
        previous["linkhash"] = "invalidated"
        state.movie_checks(response)
        assert response[k]["stage"] == "source_changed" and previous["stage"] == "conflict"
        state.ready.notify_all.assert_not_called()
        state.previews = {k: {"stamp": sync.ts()}}
        assert state.movie_checks({})[k] == check
        if existing:
            with unittest.TestCase().assertRaisesRegex(sync.Reject, "视频"):
                state.enqueue(k, "download", {})
            state.ready.notify_all.assert_not_called()
        else:
            state.enqueue(k, "download", {})
            assert state.current["jobs"][k]["stage"] == "queued"
            state.ready.notify_all.assert_called_once()

        def fetch(resolve, stage, size, identity, ua, **options):
            assert stage.parent == directory and stage.suffix == ".stage"
            assert options["check"]() and resolve()[0] == "offline" and identity == "saved"
            assert size == video["size"] and options["kind"] == "movie"
            stage.write_bytes(b"new file")
            if competing:
                # Deterministically simulate another writer winning before publication.
                (directory / competing).write_bytes(b"other writer")

        pipeline.qapi = Mock(side_effect=api)
        pipeline.tr.fetch = Mock(side_effect=fetch)
        pipeline.tr.publish = Mock(side_effect=publish)
        meter = pipeline.Meter(str(key), "a" * 16)
        result = pipeline.transfer(worker, work, {}, "download", [], {}, meter, film_choice)
        for path, (payload, stamp) in originals.items():
            assert path.read_bytes() == payload and path.stat().st_mtime_ns == stamp
        if existing:
            assert result in ("owned", "movie_conflict"), result
            assert not meter.v["done"]
            pipeline.qapi.assert_not_called()
            pipeline.tr.fetch.assert_not_called()
            pipeline.tr.publish.assert_not_called()
            assert not dest.exists() or dest.name == existing
        elif competing:
            assert result in ("owned", "movie_conflict", "current"), result
            assert not meter.v["done"]
            pipeline.tr.fetch.assert_called_once()
            pipeline.tr.publish.assert_not_called()
            assert (directory / competing).read_bytes() == b"other writer"
            assert not dest.exists() or dest.name == competing
        else:
            assert result == "stored", result
            assert meter.v["done"] == [1]
            pipeline.tr.fetch.assert_called_once()
            pipeline.tr.publish.assert_called_once()
            assert dest.read_bytes() == b"new file"
            assert set(directory.iterdir()) == set(originals) | {dest}

    scenario(201)
    scenario(202, existing="previous.mp4")
    scenario(203, existing="测试影片 203 (2024).mkv")
    scenario(204, competing="simultaneous.mp4")
    scenario(205, competing="测试影片 205 (2024).mkv")


if __name__ == "__main__":
    if sys.argv[1:] == ["--fixture"]:
        exercise()
    else:
        unittest.main()

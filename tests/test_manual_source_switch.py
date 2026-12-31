"""Run the movie transfer loop with synthetic versions and real per-run control markers."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock


@unittest.skipUnless(sys.version_info >= (3, 11), "Managed Docker runtime")
class ManualSourceSwitchTests(unittest.TestCase):
    def test_movie_source_decisions(self):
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
                cwd=home,
                env=env,
                timeout=30,
                check=True,
            )


def exercise():
    root = Path.cwd().resolve()
    assert root == Path(os.environ["FANYU_HOME"]).resolve()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
    if os.name != "posix":
        sys.modules["fcntl"] = Mock()
    import quark_worker as worker
    import shelf_cancel as stops
    import shelf_jobs as jobs
    import shelf_pipeline as pipeline
    import shelf_source as source
    from shelf_autodl import film_choice
    from shelf_links import ref

    movies = root / "scratch-films"
    jobs.MOV = pipeline.MOV = source.MOV = movies
    jobs.DOWNLOADS = True
    assert stops.PR == jobs.PR
    for directory in (movies, jobs.PR, pipeline.BASE / "cache"):
        assert directory.is_relative_to(root)
        directory.mkdir(parents=True)
    pipeline.shutil.disk_usage = Mock(return_value=Mock(free=10**12))

    def atomic(path, data, *args, **kwargs):
        path = Path(path)
        assert path.is_relative_to(root)
        path.write_text(json.dumps(data), encoding="utf-8")

    pipeline.tr.atomic = atomic
    pipeline.tr.metric = Mock()
    link = "https://pan.quark.cn/s/" + "TEST00000005"
    # The larger, first-listed file is lower resolution, to detect accidental size/order sorting.
    files = {
        "low": {
            "fid": "low",
            "name": "Film 1080p 简中.mkv",
            "kind": "video",
            "size": 2_000_000_000,
        },
        "high": {"fid": "high", "name": "Film 4K.mkv", "kind": "video", "size": 1_000_000_000},
    }
    folder = {"fid": "mix", "path": "4K + 1080p", "files": list(files.values())}
    proof = {ref(f"{folder['path']}\0{v['name']}\0{v['size']}"): 1 for v in files.values()}
    source.inspect_link = Mock(
        return_value={"scan_complete": True, "folders": [folder], "subtitles": []}
    )

    def scenario(key, case, initial=""):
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
            "proof": {ref(link): proof},
            "candidates": [{"name": title, "quark": link}],
        }
        name = title + " (2024)"
        directory = movies / name
        directory.mkdir()
        dest = directory / (name + ".mkv")
        keep = directory / "movie.nfo"
        keep.write_bytes(b"existing sidecar")
        versions = source.profile(str(key), work, {}, film_choice=film_choice)["versions"]["1"]
        assert [v["file"] for v in versions] == [files[k]["name"] for k in ("high", "low")]
        ids = {"high": versions[0]["versionId"], "low": versions[1]["versionId"]}
        start = initial or "high"
        target = "low" if start == "high" else "high"
        run = f"{key:016x}"
        picked = []
        fetched = []
        stopped = []
        observations = []
        now = [100.0]
        pipeline.time = Mock(wraps=time)
        pipeline.time.monotonic.side_effect = lambda: now[0]
        pipeline.time.time.side_effect = lambda: 1_800_000_000 + now[0]

        def api(action, *args, **kwargs):
            if action == "shelf-pick":
                spec = kwargs["body"]
                assert (spec["link"], spec["folder"]) == (link, folder["fid"])
                ((fid, filename, size),) = spec["files"]
                assert (filename, size) == (files[fid]["name"], files[fid]["size"])
                picked.append(fid)
                return {fid: {"fid": "saved-" + fid, "size": size}}
            if action == "urls":
                assert args == ("saved-" + picked[-1],)
                return {"urls": {args[0]: "offline"}, "cookie": ""}
            raise AssertionError(action)

        def fetch(resolve, stage, size, identity, ua, **options):
            assert options["run"] == run and options["check"]() and resolve()[0] == "offline"
            assert stage.parent == directory and stage.suffix == ".stage"
            fid = identity.removeprefix("saved-")
            assert fid == picked[-1] and size == files[fid]["size"]
            fetched.append(fid)
            if len(fetched) == 1:
                # Advance the clock well beyond a slow-source warning without any real sleep.
                for i in range(1, 26):
                    now[0] += 4
                    options["cb"](i * 4096, size, 1024, 1)
                observations.append(meter.v["liveVersions"]["1"].copy())
                if case == "hard_error":
                    raise pipeline.tr.TransferError("aria3")
                if case in ("switch", "cancel"):
                    stage.write_bytes(b"interrupted source")
                    with stops.publishing(run):
                        stops.queue_switch(run, 1, ids[start], ids[target])
                    if case == "cancel":
                        stops.request(run)
                    try:
                        stops.check(run)
                    except stops.SwitchVersion:
                        stopped.append("switch")
                        raise
                    except stops.Cancelled:
                        stopped.append("cancel")
                        raise
                    raise AssertionError("missing source-change signal")
            else:
                now[0] += 1
                options["cb"](4096, size, 1024, 1)
                observations.append(meter.v["liveVersions"]["1"].copy())
            stage.write_bytes(identity.encode("ascii"))

        def publish(stage, path):
            assert path == dest
            with path.open("xb") as out:
                out.write(stage.read_bytes())
            stage.unlink()

        pipeline.qapi = Mock(side_effect=api)
        pipeline.tr.fetch = Mock(side_effect=fetch)
        pipeline.tr.publish = Mock(side_effect=publish)
        meter = pipeline.Meter(str(key), run)
        result = pipeline.transfer(
            worker, work, {}, "download", [], {}, meter, film_choice, ids.get(initial, "")
        )
        expected = [start, target] if case == "switch" else [start]
        assert picked == expected and fetched == expected, (case, picked, fetched, result)
        assert [r["versionId"] for r in observations] == [ids[k] for k in expected]
        assert observations[0]["slow"] and observations[0]["canSwitch"]
        assert observations[0]["average"] == 1024
        if case == "switch":
            assert not observations[1]["slow"] and observations[1]["seconds"] == 0
        assert keep.read_bytes() == b"existing sidecar"
        assert not list(directory.glob(".fanyu-*"))
        if case == "hard_error":
            assert result == "failed" and meter.v["failed"] == [1] and not meter.v["done"]
            pipeline.tr.publish.assert_not_called()
            assert not dest.exists()
        elif case == "cancel":
            assert stopped == ["cancel"] and result == "cancelled"
            assert not meter.v["done"] and not meter.v["failed"]
            pipeline.tr.publish.assert_not_called()
            assert not dest.exists()
        else:
            assert stopped == (["switch"] if case == "switch" else [])
            assert result == "stored" and meter.v["done"] == [1] and not meter.v["failed"], (
                case,
                result,
                meter.v,
            )
            assert meter.v["total"] == files[expected[-1]]["size"]
            pipeline.tr.publish.assert_called_once()
            assert dest.read_bytes() == ("saved-" + expected[-1]).encode("ascii")
        stops.clear(run)

    scenario(311, "slow")
    scenario(312, "hard_error")
    scenario(313, "switch")
    scenario(314, "switch", initial="low")
    scenario(315, "cancel")


if __name__ == "__main__":
    if sys.argv[1:] == ["--fixture"]:
        exercise()
    else:
        unittest.main()

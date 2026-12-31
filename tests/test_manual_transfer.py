"""Exercise manual downloads with a private, disposable library and no network or tools."""

import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock


@unittest.skipUnless(sys.version_info >= (3, 11), "Managed Docker runtime")
class ManualTransferTests(unittest.TestCase):
    def test_manual_transfers(self):
        # Run in a child so user settings and the Linux-only resource shim cannot leak.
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
                check=True,
                timeout=30,
            )


def exercise():
    root = Path.cwd().resolve()
    assert Path(os.environ["FANYU_HOME"]).resolve() == root
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
    sys.modules["fcntl"] = Mock()
    sys.modules["resource"] = Mock()
    import quark_worker as worker
    import shelf_jobs as jobs
    import shelf_episodes as episodes
    import shelf_pipeline as pipeline
    import shelf_source as source
    import shelf_wait
    from shelf_links import ref

    check = unittest.TestCase()
    for folder in (jobs.TV, jobs.MOV, jobs.PR, pipeline.BASE / "cache"):
        assert folder.is_relative_to(root)
        folder.mkdir(parents=True)
    (jobs.PR / "library.json").write_text('{"library":{}}', encoding="utf-8")
    jobs.DOWNLOADS = True
    pipeline.shutil.disk_usage = Mock(return_value=Mock(free=10**12))
    pipeline.tr.atomic = Mock()
    pipeline.tr.metric = Mock()
    pipeline.tr.publish = lambda src, dest: src.rename(dest)
    pipeline.tr.media_ok = Mock(return_value=True)
    pipeline.titles.request = Mock(side_effect=AssertionError("unexpected metadata lookup"))
    source.configured = Mock(side_effect=AssertionError("unexpected alternate source"))
    choose = Mock(side_effect=AssertionError("unexpected automatic film choice"))
    url = "https://pan.quark.cn/s/" + "TEST00000002"
    names = [
        "TV 01.mkv",
        "OVA A.mkv",
        "SP B.mp4",
        "Film A.mkv",
        "Film B.mkv",
        "Special.exe",
        "Movie.zip",
        "Movie.rar",
        "Movie.7z",
        "Other.jpg",
        "Largest.mkv",
    ]
    files = [
        dict(
            fid=str(i),
            name=name,
            kind="archive" if 5 <= i <= 9 else "video",
            size=10_000_000 * (i + 1),
        )
        for i, name in enumerate(names)
    ]
    folder = dict(fid="mix", path="Mixed release", files=files)
    probe = dict(scan_complete=True, folders=[folder], passwords=["test"])
    source.inspect_link = Mock(return_value=probe)
    catalog = {}
    pipeline.catalog = lambda: catalog

    def work(key, fmt, picks, sn=0):
        proof = {
            ref(f"{folder['path']}\0{names[i]}\0{files[i]['size']}"): n for i, n in picks.items()
        }
        x = dict(
            id=key,
            n="同名作品",
            fmt=fmt,
            year="2024",
            st="FINISHED",
            ids=[None] * 4,
            tid=None,
            manualConfirmed=True,
            manualKey=("%x" % key).ljust(24, "a"),
            manualEpisodes=list(picks.values()),
            ep=max(picks.values()),
            sn=sn,
            season=sn,
            seasonNo=sn,
            first=1,
            movie=fmt == "MOVIE",
            proof={ref(url): proof},
            candidates=[dict(name="混合目录", quark=url)],
        )
        catalog[str(key)] = x
        return x

    def run(x, mode="download", ep=None):
        args = jobs.args(str(x["id"]), x)
        flags = args[args.index("autodl") + 1 :] + ["--shelf-mode", mode, "--shelf-run", "a" * 16]
        if ep is not None:
            flags.extend(["--shelf-ep", str(ep)])
        return pipeline.execute(worker, flags, choose)

    def preview(x):
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            assert run(x, "preview") == "preview"
        return json.loads(buf.getvalue().partition("=")[2])

    selected = []

    def api(op, *args, **kwargs):
        if op == "shelf-pick":
            spec = kwargs["body"]
            assert (spec["link"], spec["folder"]) == (url, "mix")
            saved = {}
            for fid, name, size in spec["files"]:
                f = files[int(fid)]
                assert (name, size) == (f["name"], f["size"])
                selected.append(fid)
                saved[fid] = dict(fid="saved-" + fid, size=size)
            return saved
        if op == "urls":
            fid = args[0]
            assert fid.removeprefix("saved-") in selected
            return dict(urls={fid: "offline"}, cookie="")
        raise AssertionError(op)

    def fetch(resolve, target, size, identity, ua, **kwargs):
        assert target.is_relative_to(root) and kwargs["check"]() and resolve()[0] == "offline"
        assert target.suffix == ".stage" and target.name.startswith(".fanyu-")
        f = files[int(identity.removeprefix("saved-"))]
        assert size == f["size"] and kwargs["video"] == (f["kind"] == "video")
        target.write_text(identity, encoding="ascii")

    pipeline.qapi = Mock(side_effect=api)
    pipeline.tr.fetch = fetch
    ova = work(101, "SPECIAL", {1: 2, 2: 5})
    tv = work(102, "TV", {0: 7}, 2)
    first = work(103, "MOVIE", {3: 1})
    second = work(104, "MOVIE", {4: 1})
    assert not jobs.active(ova, [("", 0, jobs.share(url))])
    assert len({jobs.manual_folder(x) for x in catalog.values()}) == 4
    assert episodes.missing(ova, {}) == [2, 5]
    assert episodes.missing(ova, dict(episodes=[[5, 5]])) == [2]
    assert episodes.wanted(ova, {}, [1, 2, 3, 4, 5], "episode", [1]) == []
    assert run(ova, "episode", 1) == "denied"
    with check.assertRaises(ValueError):
        episodes.layout(ova, dict(folder="同名作品"))
    duplicate_proof = {ref(url): {fp: 2 for fp in ova["proof"][ref(url)]}}
    for bad in [
        dict(manualKey="../"),
        dict(proof={}),
        dict(proof=duplicate_proof),
        dict(seasonNo=1),
        dict(manualEpisodes=[5, 5]),
    ]:
        with check.assertRaises(ValueError):
            jobs.target(dict(ova, **bad))
    assert preview(ova)["available"] == [2, 5]
    assert preview(first)["releases"] == [names[3]]
    assert preview(second)["releases"] == [names[4]]
    pipeline.qapi.assert_not_called()
    # None of the files in an automatically matched, same-title folder may be reused.
    old = jobs.TV / ova["n"] / "Season 00"
    old.mkdir(parents=True)
    old_file = old / "Old S00E02.mkv"
    old_file.write_text("keep", encoding="ascii")
    assert run(ova, "episode", 5) == "stored"
    assert preview(ova)["size"] == files[1]["size"]
    assert run(ova, "repair") == "stored"
    assert run(ova) == "current" and preview(ova)["size"] == 0
    assert selected == ["2", "1"] and old_file.read_text(encoding="ascii") == "keep"
    name = jobs.manual_folder(ova)
    dest = jobs.TV / name / "Season 00"
    assert (dest / f"{name} - S00E02.mkv").read_text(encoding="ascii") == "saved-1"
    assert (dest / f"{name} - S00E05.mp4").read_text(encoding="ascii") == "saved-2"
    view = dict(library={"101": dict(planned=2, folder=name, season=0)}, blocked={})
    episodes.enrich(catalog, view)
    assert view["library"]["101"]["disk"] == [2, 5] and not view["library"]["101"]["missing"]
    assert run(tv) == "stored"
    name = jobs.manual_folder(tv)
    assert (jobs.TV / name / "Season 02" / f"{name} - S02E07.mkv").is_file()

    # A moved, resized or duplicated file cannot fall back to another release.
    files[3]["size"] += 1
    assert run(first) == "nosource"
    files[3]["size"] -= 1
    files.append(dict(files[3], fid="copy"))
    assert run(first) == "nosource"
    files.pop()
    probe["scan_complete"] = False
    assert run(first) == "nosource"
    probe["scan_complete"] = True
    for x, fid in ((first, "3"), (second, "4")):
        assert run(x) == "stored" and run(x) == "owned" and preview(x)["size"] == 0
        name = jobs.manual_folder(x)
        assert (jobs.MOV / name / (name + ".mkv")).read_text(encoding="ascii") == "saved-" + fid
    assert selected == ["2", "1", "0", "3", "4"]
    batch = work(133, "TV", {0: 7, 1: 9}, 3)
    assert run(batch) == "stored"
    assert selected[-2:] == ["0", "1"]
    assert preview(batch)["size"] == 0
    assert run(batch) == "current"
    assert run(work(105, "MOVIE", {9: 1})) == "nosource"
    watch = shelf_wait.SourceWatches()
    watch.idx = catalog
    watch.current = {}
    watch.error = False
    for action in ("waitStart", "sourceAdd", "waitAuto", "waitResume"):
        with check.assertRaises(shelf_wait.Reject):
            watch.change_source("101", action, {})
    watch.after_source_job("101", {"stage": "failed"}, {"absent": [2]})
    watch.arm("101", [2], {}, {})
    assert not watch.current
    waiting = {"episodes": [2], "next": 0, "auto": True, "paused": False}
    watch.current = {"waiting": {"101": waiting}}
    watch.preview = Mock()
    watch.enqueue = Mock()
    watch.advance_waits()
    watch.checked("101", waiting, {"available": [2]})
    watch.preview.assert_not_called()
    watch.enqueue.assert_not_called()

    # 7z is entirely simulated. Never start a process, execute an SFX or use a member as a path.
    listing = "Path = nested/Untitled.mkv\nSize = 5\n\nPath = nested/note.txt\nSize = 2\n"
    commands = []

    def process(cmd, *, stdin, stdout, stderr):
        assert cmd[0] == "7z" and cmd[1] in ("l", "x")
        commands.append(cmd)
        if cmd[1] == "l":
            assert cmd[2:4] == ["-slt", "-ba"] and cmd[-1].endswith(".stage")
            stdout.write(listing.encode())
        else:
            assert cmd[2:5] == ["-so", "-spd", "-y"] and cmd[-2:] == ["--", "nested/Untitled.mkv"]
            stdout.write(b"video")
        proc = Mock(pid=1, returncode=0)
        return contextlib.nullcontext(proc)

    pipeline.subprocess.Popen = Mock(side_effect=process)
    pipeline.subprocess.run = Mock(side_effect=AssertionError("unexpected command"))
    archive = work(106, "OVA", {5: 8})
    assert preview(archive)["archiveEpisodes"] == [8]
    assert not source.verified_videos(probe, archive["proof"][ref(url)], "auto", "", [8])
    assert run(archive) == "stored"
    name = jobs.manual_folder(archive)
    dest = jobs.TV / name / "Season 00"
    assert (dest / f"{name} - S00E08.mkv").read_bytes() == b"video"
    assert len(list(dest.iterdir())) == 1
    for i in (6, 7, 8):
        movie = work(110 + i, "MOVIE", {i: 1})
        assert run(movie) == "stored"
        name = jobs.manual_folder(movie)
        assert (jobs.MOV / name / (name + ".mkv")).read_bytes() == b"video"
        assert len(list((jobs.MOV / name).iterdir())) == 1
    assert [c[1] for c in commands] == ["l", "x"] * 4
    assert sys.modules["resource"].prlimit.call_count == 8
    assert pipeline.tr.media_ok.call_count == 4
    bad = work(131, "MOVIE", {6: 1})
    safe = listing
    for listing in (
        "Path = ../../outside.mkv\nSize = 5",
        "Path = C:\\outside.mkv\nSize = 5",
        "Path = /absolute.mkv\nSize = 5",
        "Path = @file.mkv\nSize = 5",
        "Path = -arg.mkv\nSize = 5",
        "Path = link.mkv\nSize = 5\nSymbolic Link = ../a",
        "Path = link.mkv\nSize = 5\nHard Link = another",
        "Path = link.mkv\nSize = 5\nAttributes = A_ lrwxrwxrwx",
        "Path = nested/Untitled.mkv\nSize = 999999999999",
        "Path = foo.mkv\nPath = bar.mkv\nSize = 5",
        safe + "\nPath = other.mp4\nSize = 5",
        safe + "\nPath = ../bad.txt\nSize = 3",
        safe + "\nPath = nested.zip\nSize = 3",
        safe + "\nPath = setup.exe\nSize = 3",
    ):
        before = len(commands)
        assert run(bad) == "failed"
        assert [c[1] for c in commands[before:]] == ["l"]
        assert not list((jobs.MOV / jobs.manual_folder(bad)).iterdir())
    listing = safe
    pipeline.tr.media_ok.return_value = False
    assert run(bad) == "failed"
    assert not list((jobs.MOV / jobs.manual_folder(bad)).iterdir())
    assert not list(root.rglob("*.exe"))
    pipeline.subprocess.run.assert_not_called()
    pipeline.titles.request.assert_not_called()
    source.configured.assert_not_called()
    choose.assert_not_called()
    assert all(c.args[0] in ("shelf-pick", "urls") for c in pipeline.qapi.call_args_list)


if __name__ == "__main__":
    if sys.argv[1:] == ["--fixture"]:
        exercise()
    else:
        unittest.main()

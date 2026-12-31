"""Quality metadata, mock previews, and exact download selection in a disposable library."""

import contextlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock


@unittest.skipUnless(sys.version_info >= (3, 11), "Managed Docker runtime")
class DownloadVersionTests(unittest.TestCase):
    def test_exact_version_and_quality(self):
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
    assert Path(os.environ["FANYU_HOME"]).resolve() == root
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
    sys.modules["fcntl"] = Mock()
    import quark_worker as worker
    import shelf_jobs as jobs
    import shelf_pipeline as pipeline
    import shelf_source as source
    import shelf_quality as quality
    from shelf_autodl import film_choice
    from shelf_links import ref

    for name, path, pixels in (
        ("film.3840x1612.HEVC", "", 2160),
        ("film.1920×804", "4K Dolby Vision", 1080),
        ("Film.Full HD", "4K + 1080P", 1080),
        ("film 1080P", "4K", 1080),
        ("film 8K", "", 4320),
        ("film UHD", "", 2160),
        ("film", "Collection/4K+1080/简中", 0),
        ("film", "4K+1080/1080P", 1080),
        ("film", "4K+1080/4K", 2160),
        ("film", "1080P + 3840x1612", 0),
        ("film 720p", "4K+1080", 720),
    ):
        assert quality.resolution(name, path) == pixels, (
            name,
            path,
            quality.resolution(name, path),
        )

    def rank(name, kind="video", group="", pref="auto"):
        v = dict(name=name, folderPath="4K+1080", kind=kind, size=1_500_000_000)
        return quality.annotate(v, pref, group, 25)["rank"]

    assert rank("4K", "archive") > rank("1080p Remux DoVi 简中 HEVC DTS-HD MA 7.1", group="简中")
    assert rank("1080p", pref="1080") > rank("4K", pref="1080")
    assert rank("4K", pref="4k") > rank("8K", pref="4k")
    assert rank("4K DoVi") > rank("4K SDR")
    assert rank("1080p BluRay") > rank("1080p WEB-DL")
    assert rank("4K REMUX") > rank("4K BDRip")
    assert rank("4K TrueHD 7.1") > rank("4K AAC")
    assert rank("4K 35Mbps") > rank("4K 12Mbps")
    assert rank("1080p 简日双语") > rank("1080p")
    assert rank("4K Group", group="group") > rank("4K")
    for folder in (jobs.TV, jobs.MOV, jobs.PR, pipeline.BASE / "cache"):
        assert folder.is_relative_to(root)
        folder.mkdir(parents=True)
    (jobs.PR / "library.json").write_text('{"library":{}}', encoding="utf8")
    jobs.DOWNLOADS = True
    pipeline.shutil.disk_usage = Mock(return_value=Mock(free=10**12))
    pipeline.tr.atomic = Mock()
    pipeline.tr.metric = Mock()
    pipeline.tr.publish = lambda src, dst: src.rename(dst)
    pipeline.titles.request = Mock(return_value={"1": "正片"})
    sub = Mock()
    sys.modules["shelf_subtitles"] = sub
    link = "https://pan.quark.cn/s/" + "TEST00000003"
    names = [
        "Test Film 1080p 简中内嵌.mkv",
        "Test Film 3840x1612 REMUX DoVi HDR10+ HEVC TrueHD 7.1.mkv",
        "Test Film 2 4K.mkv",
        "Other Film 8K.mkv",
        "Test Film Trailer 8K.mkv",
        "Test Film 2019 4K.mkv",
        "Test Show S01E01 Full HD 简中.mkv",
        "Test Show S01E01 3840x1612.mkv",
        "Test Show S01E02 1920x804.mkv",
        "Test Show S01E02 4K.exe",
        "Test Show S01E02 720p 密码-PRIVATE.mkv",
        "Test Film 1920x804 BluRay.mkv",
    ]
    files = [
        dict(
            fid=f"file{i}",
            name=name,
            size=1_000_000_000 + i * 100_000,
            kind="archive" if i == 9 else "video",
        )
        for i, name in enumerate(names)
    ]
    folder = dict(path="Mixed 4K+1080", fid="private-folder", files=files)
    probe = dict(
        scan_complete=True, folders=[folder], passwords=["PRIVATE"], subtitles=[{"fid": "PRIVATE"}]
    )
    # Old cache entries are upgraded once even if the external worker cannot list subtitles.
    cache = pipeline.BASE / "cache" / (source.hashlib.sha256(link.encode()).hexdigest() + ".json")
    cache.write_text('{"scan_complete":true,"folders":[]}', encoding="utf8")
    source.qapi = Mock(return_value=dict(scan_complete=True, folders=[folder]))
    source.atomic = lambda p, d: p.write_text(json.dumps(d), encoding="utf8")
    assert source.inspect_link(link)["subtitles"] == []
    assert source.inspect_link(link)["subtitles"] == []
    source.qapi.assert_called_once()
    source.inspect_link = Mock(return_value=probe)

    def hints(x, v, d):
        assert (
            d is probe
            and v["folderPath"] == folder["path"]
            and d["subtitles"][0]["fid"] == "PRIVATE"
        )
        return "外挂简中" if v["fid"] == "file1" else ""

    sub.hints.side_effect = hints

    def work(key, fmt, proofs=None):
        movie = fmt == "MOVIE"
        sn = 1 if fmt == "TV" else 0
        title = "Test Film" if movie else "Test Show"
        x = dict(
            id=key,
            n=title,
            names={jobs.norm(title)},
            movie=movie,
            fmt=fmt,
            ep=2 if sn else 1,
            st="FINISHED",
            dur=90 if movie else 24,
            tid=str(key),
            ids=[None, None, None, "movie/" + str(key)],
            conf=1,
            year="2024",
            season=sn,
            sn=sn,
            sourceSn=sn,
            first=1,
            tm_seasons={1: 2},
            candidates=[dict(name=title, quark=link)],
        )
        if proofs:
            x["proof"] = {
                ref(link): {
                    ref(folder["path"] + "\0" + names[i] + "\0" + str(files[i]["size"])): ep
                    for i, ep in proofs.items()
                }
            }
        return x

    movie = work(110, "MOVIE")
    tv = work(120, "TV")
    extra = dict(work(130, "MOVIE", {0: 1, 1: 1}), verifiedExtra=True)
    manual = dict(
        work(900000333, "SPECIAL", {6: 5, 7: 9}),
        ep=9,
        manualEpisodes=[5, 9],
        manualKey="b" * 24,
        manualConfirmed=True,
        seasonNo=0,
        tid=None,
    )
    catalog = {str(x["id"]): x for x in (movie, tv, extra, manual)}
    pipeline.catalog = lambda: catalog

    def run(x, mode="preview", ep=0, version=None, pref="auto"):
        cmd = jobs.args(str(x["id"]), x)
        args = cmd[cmd.index("autodl") + 1 :] + [
            "--shelf-mode",
            mode,
            "--shelf-run",
            "b" * 16,
            "--shelf-quality",
            pref,
        ]
        if ep:
            args += ["--shelf-ep", str(ep)]
        if version is not None:
            args += ["--shelf-version", version]
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            status = pipeline.execute(worker, args, film_choice)
        if status != "preview":
            return status
        text = buf.getvalue().partition("=")[2]
        for secret in ("PRIVATE", link, "private-folder", '"fid"', '"link"', '"folderPath"'):
            assert secret not in text, secret
        profile = json.loads(text)
        for options in profile["versions"].values():
            assert options[0]["recommended"] and sum(v["recommended"] for v in options) == 1
            assert all(re.fullmatch("[a-f0-9]{32}", v["versionId"]) for v in options)
        return profile

    films = run(movie)
    rows = films["versions"]["1"]
    assert len(rows) == 3 and {v["file"] for v in rows} == {names[i] for i in (0, 1, 11)}
    best = rows[0]
    assert (
        best["file"] == names[1] and best["resolution"] == "4K" and best["hdr"] == "DoVi / HDR10+"
    )
    assert best["sourceType"] == "Remux" and best["codec"] == "HEVC" and "TrueHD" in best["audio"]
    assert best["bitrate"].startswith("≈") and best["external"] and best["subtitle"] == "外挂简中"
    assert films["externalEpisodes"] == [1]
    assert run(movie, pref="1080")["versions"]["1"][0]["resolution"] == "1080P"
    assert film_choice(movie, probe)[1]["name"] == names[1]
    cross = run(extra)["versions"]["1"]
    assert [v["file"] for v in cross] == [names[1], names[0]] and cross[0]["versionId"] != best[
        "versionId"
    ]
    assert run(manual)["available"] == [5, 9]
    show = run(tv)
    assert show["versions"]["1"][0]["file"] == names[7]
    assert show["versions"]["2"][0]["kind"] == "archive"
    assert show["archiveEpisodes"] == [2]
    assert run(tv, pref="1080")["versions"]["2"][0]["file"] == names[8]

    selected = []

    def api(op, *args, **kwargs):
        if op == "shelf-pick":
            spec = kwargs["body"]
            assert spec["folder"] == folder["fid"] and spec["link"] == link
            ((fid, name, size),) = spec["files"]
            selected.append(fid)
            return {fid: dict(fid="saved-" + fid, size=size)}
        if op == "urls":
            assert args[0] == "saved-" + selected[-1]
            return dict(urls={args[0]: "offline"}, cookie="")
        raise AssertionError(op)

    pipeline.qapi = Mock(side_effect=api)

    def fetch(resolve, target, size, identity, ua, **kwargs):
        assert target.is_relative_to(root) and kwargs["check"]() and resolve()[0] == "offline"
        target.write_text(identity, encoding="ascii")

    pipeline.tr.fetch = fetch
    low = next(v["versionId"] for v in rows if v["file"] == names[0])
    ep = show["versions"]["1"][1]["versionId"]
    assert run(tv, "download", version=ep) == "denied"
    assert run(movie, "download", version="wrong") == "denied"
    assert run(movie, "download", version=cross[0]["versionId"]) == "version_missing"
    assert run(tv, "episode", 2, ep) == "version_missing"
    files[0]["size"] += 1
    assert run(movie, "download", version=low) == "version_missing"
    files[0]["size"] -= 1
    assert not selected
    # On transfer failure, do not switch to the recommended version.
    pipeline.tr.fetch = Mock(side_effect=ValueError("failure"))
    assert run(movie, "download", version=low) == "failed"
    assert selected == ["file0"]
    pipeline.tr.fetch = fetch
    assert run(movie, "download", version=low) == "stored"
    assert selected == ["file0", "file0"]
    path, v = sub.attach.call_args.args[1][1]
    assert v["versionId"] == low and path.read_text(encoding="ascii") == "saved-file0"
    assert run(tv, "episode", 1, ep) == "stored"
    assert selected[-1] == "file6"
    assert run(manual, "episode", 9, run(manual)["versions"]["9"][0]["versionId"]) == "stored"
    assert selected[-1] == "file7" and sub.attach.call_args.args[1][9][1]["number"] == 9
    assert all(call.args[0] in ("shelf-pick", "urls") for call in pipeline.qapi.call_args_list)


if __name__ == "__main__":
    if sys.argv[1:] == ["--fixture"]:
        exercise()
    else:
        unittest.main()

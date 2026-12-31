"""Strict share and file bindings for split seasons. No external worker or real media."""

from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch


@unittest.skipUnless(sys.version_info >= (3, 11), "Managed Docker runtime")
class SegmentSources(unittest.TestCase):
    def test_preview_and_transfer(self):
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
    home = Path.cwd().resolve()
    assert Path(os.environ["FANYU_HOME"]).resolve() == home
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
    sys.modules["fcntl"] = Mock()
    sys.modules["resource"] = Mock()
    import shelf_match as match
    import shelf_transfer as tr

    match.PR = home / "private"
    tr.BASE = home / "temp"
    tr.atomic = Mock()
    import shelf_jobs as jobs

    jobs.TV = home / "tv"
    jobs.MOV = home / "movie"
    jobs.DOWNLOADS = True
    jobs.canonical_name = Mock(return_value="Test")
    jobs.ensure_allowed = Mock()
    import shelf_source as source
    import shelf_pipeline as pipeline
    from shelf_autodl import film_choice
    from shelf_links import ref

    season = jobs.TV / "Test" / "Season 01"
    for path in (match.PR, tr.BASE / "cache", season):
        path.mkdir(parents=True)
    for n in (1, 12, 16):
        (season / f"Test - S01E{n:02}.mkv").write_bytes(b"other part")
    first, second, ignored = (
        "https://pan.quark.cn/s/TEST" + f"{n:08}" for n in (61, 62, 63)
    )
    a, b = ref(first), ref(second)
    folder = "Test/Season 01"
    files = [
        dict(
            fid=str(n), name=name, size=10**8 + n, kind="archive" if n == 3 else "video"
        )
        for n, name in enumerate(
            (
                "Test S01E01 8K.mkv",
                "Test S01E13 1080p.mkv",
                "Test S01E13 2160p.mkv",
                "Test S01E14.zip",
                "Test S01E15.webm",
                "Test S01E16 8K.mkv",
            )
        )
    ]
    subtitles = [
        dict(
            fid=f"sub{i}",
            folder="mixed",
            path=folder,
            size=500,
            name=Path(files[i]["name"]).stem + ".CHS.ass",
        )
        for i in (0, 1, 2)
    ]
    probe = dict(
        scan_complete=True,
        passwords=["test"],
        subtitles=subtitles,
        folders=[
            dict(path=folder, fid="mixed", files=files),
            dict(
                path="Test/unrelated",
                fid="wrong",
                files=[dict(files[2], fid="wrong_file")],
            ),
        ],
    )
    backup = dict(probe, folders=[dict(probe["folders"][0], files=[files[4]])])

    def fp(i):
        return ref(f"{folder}\0{files[i]['name']}\0{files[i]['size']}")

    x = dict(
        segment=True,
        id=62,
        n="下篇",
        fmt="TV",
        movie=False,
        st="FINISHED",
        tid="11",
        ids=[0, 0, 0, "tv/11/season/1/episode/13"],
        conf=1,
        sourceSn=1,
        sn=1,
        season=1,
        first=13,
        ep=3,
        coverage=[1, 2, 3],
        candidates=[
            dict(name="Test", quark=first, kdocs_alternates=[ignored]),
            dict(quark=ignored),
            dict(quark=second),
        ],
        proof={a: {fp(1): 1, fp(3): 2}},
        auditProof={a: {fp(2): 1}, b: {fp(4): 3}},
        auditOnlyCodes=[b],
    )
    before = deepcopy(x)
    assert source.layout(x, {}) == (first, "Test", 1, 12, season)
    for bad in ({"offset": 0}, {"season": 2}, {"mixed": True}):
        with unittest.TestCase().assertRaises(ValueError):
            source.layout(x, bad)
    source.inspect_link = Mock(
        side_effect=lambda link, *a, **kw: {first: probe, second: backup}[link]
    )
    forbidden = Mock(side_effect=AssertionError("unexpected unverified source"))
    source.candidates = source.configured = source.qapi = forbidden
    pool, report = source.pool_for(x, film_choice=forbidden)
    assert [r["episodes"] for r in report] == [[1, 2], [3]]
    assert [v["fid"] for v in pool[1]] == ["2", "1"]
    assert pool[1][0]["logical"] == 1 and pool[1][0]["number"] == 13
    assert pool[3][0]["link"] == second
    assert film_choice(x, probe, all_versions=True) == []
    assert x == before
    preview = source.profile("62", x, {})
    assert preview["available"] == [1, 2, 3]
    assert preview["archiveEpisodes"] == [2] and preview["externalEpisodes"] == [1]
    assert preview["alternatives"] == {"1": 2}
    assert preview["size"] == sum(files[i]["size"] for i in (2, 3, 4))
    for secret in (first, second, ignored, fp(1), "wrong_file"):
        assert secret not in json.dumps(preview)
    versions = preview["versions"]["1"]
    chosen = versions[1]["versionId"]
    assert versions[0]["recommended"] and chosen != versions[0]["versionId"]
    assert source.pool_for(x, quality="1080")[0][1][0]["versionId"] == chosen
    assert not source.pool_for(dict(x, infoOnly=True))[0]
    assert not source.pool_for(dict(x, proof={}, auditProof={}))[0]
    assert not source.pool_for(dict(x, proof={a: {fp(1): True}}, auditProof={}))[0]
    assert not source.pool_for(dict(x, coverage=[True, 2]))[0]
    assert not source.pool_for(dict(x, proof={a: {fp(1): 4}}, auditProof={}))[0]
    assert set(source.pool_for(dict(x, coverage=[1, 2]))[0]) == {1, 2}
    assert all(
        call.args[0] in (first, second) for call in source.inspect_link.call_args_list
    )

    def transfer(kind, library=None, ep=None, version="", row=x):
        m = pipeline.Meter("62", "a" * 16)
        code = pipeline.transfer(
            Mock(), row, library or {}, kind, [ep] if ep else [], {}, m, version=version
        )
        return code, m.v

    pipeline.qapi = pipeline.account_url = forbidden
    checked = dict(x, auditProof={}, proof={a: {fp(1): 1}}, coverage=[1])
    for changed in (
        dict(probe, scan_complete=False),
        dict(probe, error="incomplete"),
        dict(probe, folders=[dict(probe["folders"][0], path="Test/Season 02")]),
        dict(
            probe, folders=[dict(probe["folders"][0], files=[dict(files[1], size=42)])]
        ),
        dict(
            probe,
            folders=[
                dict(probe["folders"][0], files=[files[1], dict(files[1], fid="other")])
            ],
        ),
    ):
        with patch.object(source, "inspect_link", return_value=changed):
            assert not source.pool_for(checked)[0]
    assert transfer("episode", ep=2, row=checked)[0] == "denied"
    assert transfer("episode", ep=1, row=dict(x, infoOnly=True))[0] == "denied"
    assert transfer("episode", ep=2, version=chosen)[0] == "version_missing"
    stale = dict(x, proof={a: {fp(3): 2}})
    assert transfer("episode", ep=1, version=chosen, row=stale)[0] == "version_missing"
    assert (
        transfer("episode", ep=1, version=chosen, row=dict(x, id=63))[0]
        == "version_missing"
    )
    forbidden.assert_not_called()

    # The real selection and naming code runs with only local fake file contents.
    picked, attached = [], []

    def fake_api(action, *args, body=None, **kwargs):
        if action == "urls":
            assert args == ("sub1",)
            return {"urls": {"sub1": "https://example.invalid/sub"}, "cookie": ""}
        assert action == "shelf-pick" and body["folder"] == "mixed"
        if body.get("purpose") == "subtitle":
            attached.extend(body["files"])
        else:
            picked.extend((body["link"], row[0]) for row in body["files"])
        return {fid: dict(fid=fid, size=size) for fid, name, size in body["files"]}

    def fetch(resolve, dest, size, fid, ua, **kwargs):
        assert dest.is_relative_to(home) and kwargs["check"]()
        dest.write_text(fid, encoding="utf8")

    def extract(stage, dest, v, passwords, manual, run):
        assert manual and stage.read_text() == "3" and v["number"] == 14
        dest.write_text("unpacked")
        return ".mkv"

    pipeline.qapi = fake_api
    pipeline.addsub = Mock(return_value=True)
    pipeline.titles.request = Mock(
        return_value={"13": "开场", "14": "转机", "15": "尾声"}
    )
    pipeline.shutil.disk_usage = Mock(return_value=Mock(free=10**12))
    pipeline.extract = Mock(side_effect=extract)
    tr.publish = lambda src, dst: src.rename(dst)
    tr.fetch = fetch
    tr.metric = Mock()
    assert transfer("episode", ep=1, version=chosen)[0] == "stored"
    assert picked == [(first, "1")]
    assert attached == [["sub1", subtitles[1]["name"], 500]]
    dest = season / "Test - S01E13 - 开场.mkv"
    assert dest.read_text() == "1"
    assert pipeline.addsub.call_args.args[1] == dest
    assert source.profile("62", x, {})["size"] == files[3]["size"] + files[4]["size"]
    assert transfer("episode", ep=1)[0] == "current"
    code, meter = transfer("repair", dict(planned=26, episodes=[[3, 0]]))
    assert code == "stored" and meter["goal"] == [2] and meter["done"] == [2]
    pipeline.extract.assert_called_once()
    assert (season / "Test - S01E14 - 转机.mkv").read_text() == "unpacked"
    code, meter = transfer("download")
    assert code == "stored" and meter["goal"] == [3] and meter["absent"] == []
    assert (season / "Test - S01E15 - 尾声.webm").read_text() == "4"
    assert transfer("download")[0] == "current"
    assert transfer("repair")[0] == "current"
    assert source.profile("62", x, {})["size"] == 0
    assert picked == [(first, "1"), (first, "3"), (second, "4")]
    assert sorted(pipeline.disk(season, 1)) == [1, 12, 13, 14, 15, 16]
    forbidden.assert_not_called()


if __name__ == "__main__":
    if "--fixture" in sys.argv:
        blocked = Mock(side_effect=AssertionError("unexpected network or subprocess"))
        with (
            patch("socket.socket.connect", blocked),
            patch("subprocess.Popen", blocked),
        ):
            exercise()
        blocked.assert_not_called()
    else:
        unittest.main()

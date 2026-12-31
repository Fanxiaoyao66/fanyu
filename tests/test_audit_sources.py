"""Exercise audited sources in a disposable catalog with no network, workers or media."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock


@unittest.skipUnless(sys.version_info >= (3, 11), "Managed Docker runtime")
class AuditedSources(unittest.TestCase):
    def test_audited_sources(self):
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("FANYU_", "JELLYFIN_", "TMDB_"))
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
    match.DATA = home / "data"
    match.SITE = home / "site"
    tr.BASE = home / "transfer"
    import shelf_jobs as jobs

    jobs.TV = home / "tv"
    jobs.MOV = home / "movie"
    jobs.DOWNLOADS = True
    jobs.ensure_allowed = Mock()
    import shelf_index as index
    import shelf_episodes as episodes
    import shelf_source as source
    import shelf_pipeline as pipeline
    import shelf_subtitles
    from shelf_autodl import film_choice
    from shelf_links import ref

    for path in (
        match.PR,
        match.DATA / "anime-meta",
        match.SITE,
        tr.BASE / "cache",
        jobs.TV,
        jobs.MOV,
    ):
        path.mkdir(parents=True, exist_ok=True)
    (match.DATA / "anime_metadata_v4.json").write_text('{"records":{}}')
    (match.DATA / "anime-meta/selected.json").write_text("{}")
    (match.DATA / "anime_catalog_enriched.json").write_text("[]")
    url, alternate = (
        "https://pan.quark.cn/s/TEST" + s for s in ("00000011", "00000012")
    )
    files = [
        dict(
            fid=str(i),
            name=name,
            size=(i + 1) * 10**8,
            kind="archive" if i == 3 else "video",
        )
        for i, name in enumerate(
            (
                "Series S01E25 1080p.mkv",
                "Series S01E25 2160p.mkv",
                "Series S01E27 720p.mkv",
                "Series S01E28 1080p.exe",
                "Movie A.mkv",
                "Movie B 8K.mkv",
                "Unrelated S02E02 8K.mkv",
            )
        )
    ]
    folder = dict(fid="mixed", path="mixed/collection", files=files)
    probe = dict(folders=[folder], scan_complete=True, passwords=["test"])
    source.inspect_link = Mock(return_value=probe)
    source.configured = Mock(side_effect=AssertionError("unexpected source"))
    source.qapi = pipeline.qapi = Mock(side_effect=AssertionError("unexpected API"))

    def proof(picks):
        return {
            ref(f"{folder['path']}\0{files[i]['name']}\0{files[i]['size']}"): number
            for i, number in picks.items()
        }

    def bind(rows, sel, sources, raw):
        for key, picks in {
            "101": {0: 1, 1: 1, 2: 3, 3: 4},
            "102": {4: 1},
            "103": {1: 2, 2: 4},
        }.items():
            rows[key].update(
                auditProof={ref(url): proof(picks)}, auditOnlyCodes=[ref(url)]
            )
            sources[key].append(
                dict(quark=url, name="mixed", kdocs_alternates=[alternate])
            )

    index.private = bind
    rows = [
        dict(
            id=k,
            ids=[None, None, None, "tv/23/season/1/episode/25"],
            fmt=fmt,
            year="2020",
            seasonNo=sn,
            auditOnly=True,
            infoOnly=True,
            ep=total,
            n="Same",
            j="",
            alt=[],
            st="FINISHED",
        )
        for k, fmt, sn, total in (
            (101, "TV", 2, 5),
            (102, "MOVIE", 0, 1),
            (103, "OVA", 0, 4),
        )
    ]
    # An existing informational cour still delimits neighbouring TMDB episodes.
    rows[0]["audit"] = {"base": {"infoOnly": True}}
    before = dict(
        rows[0],
        id=104,
        auditOnly=False,
        infoOnly=False,
        audit={},
        ids=[None] * 3 + ["tv/23"],
    )
    after = dict(before, id=105, ids=[None] * 3 + ["tv/23/season/1/episode/38"])
    (match.SITE / "catalog.js").write_text(
        "catalog=" + json.dumps({"items": rows + [before, after]}) + ";"
    )
    idx = match.catalog()
    assert idx.pop("104")["end"] == 24 and idx.pop("105")["season"] == 3
    x, movie, ova = idx.values()
    assert x["auditEpisodes"] == [1, 3, 4]
    assert not x.get("manualConfirmed") and x["first"] == 1 and x["tid"] is None
    assert len({jobs.manual_folder(row) for row in idx.values()}) == 3
    assert not jobs.active(x, [("same", 2, match.share(url))])
    assert episodes.layout(x, {})[2:4] == (2, 0)
    assert episodes.layout(ova, {})[2:4] == (0, 0)
    for fmt in ("TV", "TV_SHORT", "WEB", "ONA", "OVA"):
        for sn in (0, 2, 99):
            item = dict(ova, fmt=fmt, sn=sn, season=sn, seasonNo=sn)
            assert episodes.layout(item, {})[2:4] == (sn, 0)
    for item in (dict(ova, fmt="SPECIAL"), movie):
        with unittest.TestCase().assertRaises(ValueError):
            jobs.target(dict(item, seasonNo=1))
    assert episodes.missing(x, {"episodes": [[1, 1]]}) == [3, 4]
    assert episodes.wanted(x, {}, [1, 2, 3, 4, 5], "episode", [2]) == []
    assert episodes.candidates(x, probe) == {}
    assert film_choice(movie, probe, all_versions=True) == []
    check = unittest.TestCase()
    with check.assertRaises(ValueError):
        jobs.target(dict(x, auditProof={}))
    with check.assertRaises(ValueError):
        episodes.layout(x, {"folder": "Same"})
    with check.assertRaises(ValueError):
        jobs.target(dict(x, auditProof={ref(url): proof({0: True})}))

    preview = source.profile("101", x, {})
    assert preview["available"] == [1, 3, 4] and preview["archiveEpisodes"] == [4]
    assert preview["versions"]["1"][0]["file"] == files[1]["name"]
    assert preview["alternatives"] == {"1": 2}
    assert url not in json.dumps(preview)
    assert source.pool_for(x, "1080")[0][1][0]["fid"] == "0"
    assert source.pool_for(movie, film_choice=film_choice)[0][1][0]["fid"] == "4"
    existing = dict(
        movie,
        infoOnly=False,
        auditOnly=False,
        verifiedExtra=True,
        tid="23",
        ids=[None, None, None, "movie/23"],
        conf=1,
        proof={},
    )
    assert jobs.target(existing)[2] is None
    assert source.pool_for(existing, film_choice=film_choice)[0][1][0]["fid"] == "4"
    assert all(call.args[0] == url for call in source.inspect_link.call_args_list)

    # A stale or duplicated fingerprint, incomplete scan, or an unrelated single movie
    # must not enter the ordinary matcher even when it would otherwise have a fallback.
    for invalid in (
        dict(probe, scan_complete=False),
        dict(probe, folders=[dict(folder, files=[files[5]])]),
        dict(probe, folders=[dict(folder, files=[dict(files[4], size=123)])]),
        dict(
            probe, folders=[dict(folder, files=[files[4], dict(files[4], fid="other")])]
        ),
    ):
        source.inspect_link.return_value = invalid
        fallback = Mock(side_effect=AssertionError("unexpected film search"))
        assert source.pool_for(movie, film_choice=fallback)[0] == {}
        fallback.assert_not_called()
    source.inspect_link.return_value = probe

    # An existing share keeps its own encodes. Only the reviewed file changes episode.
    source.configured = Mock(return_value=[])
    old = dict(
        x,
        auditOnly=False,
        auditOnlyCodes=[ref(alternate)],
        auditProof={ref(url): proof({0: 3}), ref(alternate): proof({1: 3})},
        proof={},
        candidates=[dict(quark=url), dict(quark=alternate)],
    )

    def prior(*args):
        return {
            1: [
                source.annotate(
                    dict(
                        files[i],
                        number=1,
                        label="old",
                        folder="mixed",
                        folderPath=folder["path"],
                    ),
                    minutes=24,
                )
                for i in (0, 2)
            ]
        }

    source.candidates = Mock(side_effect=prior)
    pool, report = source.pool_for(old)
    source.candidates.assert_called_once()
    assert set(pool) == {1, 3} and [v["fid"] for v in pool[1]] == ["2"]
    assert [v["fid"] for v in pool[3]] == ["1", "0"]
    assert [row["episodes"] for row in report] == [[1, 3], [3]]
    source.candidates = Mock(side_effect=ValueError("legacy numbering"))
    pool, _ = source.pool_for(old)
    assert list(pool) == [3] and len(pool[3]) == 2

    # Simulate a publish only into the disposable library; no worker or real transfer runs.
    tr.atomic = tr.metric = Mock()
    tr.publish = lambda src, dst: src.rename(dst)
    shelf_subtitles.attach = Mock()
    pipeline.titles.names = Mock(return_value={})
    pipeline.shutil.disk_usage = Mock(return_value=Mock(free=10**12))
    picked = []

    def pick(batch):
        picked.extend(v["fid"] for v in batch)
        return {v["fid"]: v for v in batch}

    def fetch(resolve, dst, size, fid, ua, **kwargs):
        assert dst.is_relative_to(home) and kwargs["check"]()
        dst.write_text(fid)

    def extract(stage, out, v, passwords, manual, run):
        assert manual and stage.read_text() == "3"
        out.write_text("unpacked")
        return ".mkv"

    pipeline.pick_files = pick
    tr.fetch = fetch
    pipeline.extract = Mock(side_effect=extract)
    meter = pipeline.Meter("101", "a" * 16)
    assert pipeline.transfer(Mock(), x, {}, "download", [], {}, meter) == "stored"
    pipeline.extract.assert_called_once()
    assert sorted(picked) == ["1", "2", "3"]
    _, name, sn, _, path = episodes.layout(x, {})
    assert {n: f.read_text() for n, f in episodes.disk(path, sn).items()} == {
        1: "1",
        3: "2",
        4: "unpacked",
    }
    assert episodes.wanted(x, {}, [1, 3, 4]) == []

    show = dict(
        Id="show", Name="Same", Path=str(jobs.TV / name), ProviderIds={"Tmdb": "23"}
    )
    entries = [
        dict(
            Id=str(n),
            SeriesId="show",
            ParentIndexNumber=2,
            IndexNumber=n,
            UserData={"Played": True},
        )
        for n in (1, 3, 4)
    ]
    library, _, _ = match.mapped(idx, [], [show], entries)
    assert list(library) == ["101"]
    assert library["101"]["planned"] == 5 and not library["101"]["done"]
    assert library["101"]["offset"] == 0 and library["101"]["season"] == 2
    pipeline.qapi.assert_not_called()


if __name__ == "__main__":
    exercise()

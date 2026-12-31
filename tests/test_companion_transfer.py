"""End-to-end queue checks using a disposable library and a synthetic mixed folder."""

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
class CompanionTransferTests(unittest.TestCase):
    def test_verified_transfers(self):
        # Isolate settings, the worker's module cache, and the lock shim from other tests.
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
    assert Path(os.environ["FANYU_HOME"]).resolve() == Path.cwd().resolve()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
    sys.modules["fcntl"] = Mock()
    import quark_worker as worker
    import shelf_autodl
    import shelf_jobs as jobs
    import shelf_match
    import shelf_pipeline as pipeline
    import shelf_source as source
    from shelf_links import ref

    for folder in (jobs.TV, jobs.MOV, jobs.PR, pipeline.BASE / "cache"):
        assert folder.is_relative_to(Path.cwd().resolve())
        folder.mkdir(parents=True)
    (jobs.PR / "library.json").write_text('{"library":{}}', encoding="utf-8")
    jobs.DOWNLOADS = True
    pipeline.shutil.disk_usage = Mock(return_value=Mock(free=10**12))
    pipeline.tr.atomic = Mock()  # Skip the Linux-only progress file permissions.
    pipeline.tr.metric = Mock()
    pipeline.tr.publish = lambda src, dest: src.rename(dest)
    pipeline.titles.request = Mock(return_value={"1": "正片", "3": "特别篇标题"})
    source.configured = Mock(side_effect=AssertionError("Unverified sources are not eligible"))
    link = "https://pan.quark.cn/s/" + "TEST00000001"
    names = ["TV S01E01.mkv", "OVA 2160p.mkv", "OVA 简日双语 1080p.mkv", "Film A.mkv", "Film B.mkv"]
    files = [
        dict(fid=str(i), name=name, kind="video", size=(i + 1) * 100_000_000)
        for i, name in enumerate(names)
    ]
    folder = dict(fid="mixed", path="Mixed release", files=files)
    source.inspect_link = Mock(return_value=dict(scan_complete=True, folders=[folder]))

    def work(key, title, indices, movie=False):
        route = f"movie/{key}" if movie else f"tv/{key}/season/0/episode/3"
        proofs = {ref(f"{folder['path']}\0{names[i]}\0{files[i]['size']}"): 1 for i in indices}
        return dict(
            id=key,
            n=title,
            parentName="测试动画",
            verifiedExtra=True,
            movie=movie,
            ep=1,
            year="2020",
            st="FINISHED",
            conf=1,
            fmt="MOVIE" if movie else "OVA",
            tid=str(key),
            ids=[None, None, key, route],
            sn=0,
            season=0,
            first=3,
            proof={ref(link): proofs},
            candidates=[dict(name=title, quark=link)],
        )

    ova = work(101, "测试动画 特别篇", [1, 2])
    first = work(102, "测试电影甲", [3], movie=True)
    second = work(103, "测试电影乙", [4], movie=True)
    pipeline.catalog = lambda: {str(x["id"]): x for x in (ova, first, second)}

    # A watched regular season and another special must not mark this OVA watched.
    show = dict(Id="show", Name="测试动画", ProviderIds={"Tmdb": "101"})
    episode = dict(SeriesId="show", IndexNumber=1, ParentIndexNumber=1, UserData={"Played": True})
    tv = dict(ova, id=100, sn=1, season=1, first=1, fmt="TV", n=show["Name"], verifiedExtra=False)
    index = {str(x["id"]): dict(x, end=None, sourceSn=0) for x in (tv, ova, first, second)}
    episodes = [dict(episode, Id="regular"), dict(episode, Id="sp1", ParentIndexNumber=0)]
    library, _, _ = shelf_match.mapped(index, [], [show], episodes)
    assert library["100"]["done"] and "101" not in library
    episodes.append(dict(episode, Id="sp3", ParentIndexNumber=0, IndexNumber=3, UserData={}))
    play = {}
    movie = dict(Id="film", Name=first["n"], ProviderIds={"Tmdb": "102"}, UserData={})
    library, _, _ = shelf_match.mapped(index, [movie], [show], episodes, play)
    assert library["100"]["done"] and not library["101"]["done"]
    assert library["101"]["season"] == 0 and library["101"]["episodes"][0][:2] == [1, 3]
    assert play["101"]["parts"][0]["id"] == "sp3"
    assert "102" in library and "103" not in library

    def command(x, mode):
        args = jobs.args(str(x["id"]), x)
        flags = args[args.index("autodl") + 1 :] + ["--shelf-mode", mode, "--shelf-run", "a" * 16]
        if mode == "episode":
            flags.extend(["--shelf-ep", "1"])
        return pipeline.execute(worker, flags, shelf_autodl.film_choice)

    picked = []

    def api(op, *args, **kwargs):
        if op == "shelf-pick":
            spec = kwargs["body"]
            assert (spec["link"], spec["folder"]) == (link, "mixed")
            ((fid, title, size),) = spec["files"]
            assert (title, size) == (names[int(fid)], files[int(fid)]["size"])
            picked.append(fid)
            return {fid: dict(fid="saved-" + fid, size=size)}
        if op == "urls":
            assert args == ("saved-" + picked[-1],)
            return dict(urls={args[0]: "offline"}, cookie="")
        raise AssertionError(f"Unexpected action {op}")

    def fetch(resolve, target, size, identity, ua, **kwargs):
        assert target.is_relative_to(Path.cwd().resolve()) and kwargs["check"]()
        assert resolve()[0] == "offline" and identity == "saved-" + picked[-1]
        target.write_text(identity, encoding="ascii")

    pipeline.qapi = Mock(side_effect=api)
    pipeline.tr.fetch = fetch
    for x, index in ((ova, 2), (first, 3), (second, 4)):
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            assert command(x, "preview") == "preview"
        preview = json.loads(buf.getvalue().partition("=")[2])
        assert preview["available"] == [1] and preview["releases"] == [names[index]]
        assert preview["size"] == files[index]["size"]
    pipeline.qapi.assert_not_called()

    # An unrelated special does not satisfy the requested episode. E03 does on a retry.
    specials = jobs.TV / ova["parentName"] / "Season 00"
    specials.mkdir(parents=True)
    (specials / "Other S00E01.mkv").write_text("existing", encoding="ascii")
    assert command(ova, "episode") == "stored"
    target = specials / "测试动画 - S00E03 - 特别篇标题.mkv"
    assert target.read_text(encoding="ascii") == "saved-2"
    pipeline.titles.request.assert_called_once_with(101, 0)
    assert command(ova, "download") == "current"
    assert picked == ["2"]

    # A stale snapshot cannot fall back to the largest file, even in the correct folder.
    files[3]["size"] += 1
    assert command(first, "download") == "nosource"
    assert picked == ["2"]
    files[3]["size"] -= 1
    for x, expected in ((first, "3"), (second, "4")):
        assert command(x, "download") == "stored"
        name = x["n"] + " (2020)"
        target = jobs.MOV / name / (name + ".mkv")
        assert target.read_text(encoding="ascii") == "saved-" + expected
        assert command(x, "download") == "owned"
    assert picked == ["2", "3", "4"]
    assert [c.args[0] for c in pipeline.qapi.call_args_list] == ["shelf-pick", "urls"] * 3


if __name__ == "__main__":
    if sys.argv[1:] == ["--fixture"]:
        exercise()
    else:
        unittest.main()

"""Offline audit import, publication, and revalidation against a disposable inventory."""

from contextlib import redirect_stdout
from copy import deepcopy
import gzip
import hashlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch


@unittest.skipUnless(sys.version_info >= (3, 11), "Managed Docker runtime")
class AuditLedgerTests(unittest.TestCase):
    def test_offline_ledger(self):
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
    import shelf_audit as audit
    import shelf_audit_import as importer
    import shelf_manual as manual
    import shelf_match as match
    import shelf_review as review
    from shelf_links import ref
    from shelf_wait import Reject

    check = unittest.TestCase()
    private, site, data = match.PR, match.SITE, match.DATA
    inventory = private.parent / "inventory"
    for folder in (private, site, data / "anime-meta", inventory):
        assert folder.is_relative_to(home)
        folder.mkdir(parents=True, exist_ok=True)

    def put(path, obj):
        path.write_bytes(manual.packed(obj))

    first, second = (
        "https://pan.quark.cn/s/TEST" + s for s in ("00000021", "00000022")
    )
    a, b = ref(first), ref(second)
    raw = [dict(name="原作", quark=first), dict(name="补录", quark=second)]
    key = hashlib.sha256(("原作\0" + first).encode()).hexdigest()
    put(data / "anime_catalog_enriched.json", raw)
    put(
        data / "anime_metadata_v4.json",
        dict(records={key: dict(uid="existing", bangumi_id=38)}),
    )
    put(data / "anime-meta/selected.json", {})
    personal = private / "personal.json"
    state = dict(jobs={"90": dict(stage="stored")}, waiting={}, favorites=[38])
    put(personal, state)
    queue_before = personal.read_bytes()

    folder = "private/season"

    def evidence(code, name, size):
        fp = ref(f"{folder}\0{name}\0{size}")
        return dict(code=code, path=folder, fp=fp, name=name, size=size)

    files = [
        evidence(a, "Series 25 1080p.mkv", 50000000),
        evidence(a, "Series 25 2160p.mkv", 80000000),
        evidence(b, "Series 26.mkv", 40000000),
        evidence(a, "Original S01E02.mkv", 70000000),
        evidence(b, "Original S01E02 4K.mkv", 90000000),
        evidence(b, "Trailer.mp4", 3000000),
        evidence(a, "Unknown.mkv", 8000000),
    ]
    ids = [audit.uid(f) for f in files]

    def scan(code, rows=files, partial=False):
        pairs = [[f["name"], f["size"]] for f in rows if f["code"] == code]
        put(
            inventory / (code + ".json"), dict(folders={folder: pairs}, partial=partial)
        )

    scan(a)
    scan(b)
    case = ("38", 2, "季度待核对")
    cid = review.case_id(case)
    ev = dict(
        owner="38", season=2, type="TV", candidates=[], partial=False, files=files
    )
    snapshot = dict(at=1234, review=[case], reviewEvidence={cid: ev})
    put(private / "series.json", snapshot)
    base = dict(
        id=38,
        n="原作",
        j="原作",
        alt=[],
        ids=[11, 12, 38, "tv/123"],
        fmt="TV",
        seasonNo=1,
        ep=2,
        year="2021",
        coverage=[1],
        shareCount=1,
        t={},
        r=[],
    )
    original = dict(items=[base], discovery={}, metrics={})
    public = site / "catalog.js"
    public.write_bytes(b"window.SHELF=" + manual.packed(original) + b";")
    before = public.read_bytes()
    ledger = private / "audit-v1.json"

    plan = importer.export(snapshot)
    assert [row["id"] for row in plan["cases"][cid]["files"]] == ids
    assert first not in str(plan) and all(
        "code" not in row for row in plan["cases"][cid]["files"]
    )
    aid = "222"
    target = str(800_000_000 + int(aid))
    plan["works"][aid] = dict(
        title="续篇", seasonNo=2, year=2024, fmt="TV", ep=2, owner="38"
    )
    entries = [
        ("match", aid, 1),
        ("match", aid, 1),
        ("match", aid, 2),
        ("known", "38", 2),
        ("known", "38", 2),
        ("extra", "", 0),
        ("check", "", 0),
    ]
    for uid, (status, work, episode) in zip(ids, entries):
        plan["files"][uid] = dict(
            caseId=cid,
            status=status,
            target=work,
            episode=episode,
            reason="参考目录编号",
            title="候选",
        )
    meta = dict(
        id=int(aid),
        idMal=333,
        title={"native": "続編"},
        startDate={"year": 2024},
        format="TV",
        episodes=2,
        status="FINISHED",
    )
    metadata = ({aid: meta}, {}, {}, {})

    def compile_plan(
        doc=plan,
        current=snapshot,
        records=None,
        source=metadata,
        prior=None,
        page=original,
    ):
        return importer.compile_plan(
            deepcopy(doc),
            current,
            deepcopy(page),
            manual.Inventory(),
            records or {},
            source,
            prior,
        )

    def project(db, page=original, current=snapshot):
        return manual.project(
            deepcopy(page), current, {}, manual.Inventory(), audit_db=db
        )

    # No metadata lookup can fall back to a live provider. Old plans cannot bind new files.
    with patch.dict(sys.modules, {"shelf_build": Mock(), "duckdb": Mock()}):
        with check.assertRaises(Reject):
            importer.load_metadata({aid})
    with check.assertRaises(Reject):
        compile_plan(dict(plan, at=snapshot["at"] - 1))
    with check.assertRaises(Reject):
        compile_plan(current=dict(snapshot, reviewEvidence={}))
    for changed in (
        {},
        {aid: dict(meta, episodes=3)},
        {aid: dict(meta, startDate={"year": 2019})},
    ):
        invalid = compile_plan(source=(changed, {}, {}, {}))
        assert target not in invalid["works"]
        assert invalid["files"][ids[0]]["status"] == "check"
        assert not invalid["files"][ids[0]].get("target")
    partial = dict(snapshot, reviewEvidence={cid: dict(ev, partial=True)})
    invalid = compile_plan(current=partial)
    assert not any(row.get("target") for row in invalid["files"].values())
    assert len(project(invalid, current=partial)["items"]) == 1
    oversized = deepcopy(plan)
    oversized["files"][ids[2]]["episode"] = 3
    assert compile_plan(oversized)["files"][ids[2]]["status"] == "check"
    bad_season = deepcopy(plan)
    bad_season["works"][aid]["seasonNo"] = 100
    with check.assertRaises(Reject):
        compile_plan(bad_season)

    # Keep a multi-file anthology separate from its movie route and from sibling seasons.
    anthology = deepcopy(original)
    anthology["items"][0].update(fmt="MOVIE", ids=[11, 12, 38, "movie/123"], seasonNo=0)
    grouped = compile_plan(page=anthology)
    isolated = project(grouped, anthology)
    item = isolated["items"][0]
    assert item["auditOnly"] and item["fmt"] == "SPECIAL" and item["coverage"] == [2]
    assert item["releaseFormat"] == "MOVIE" and item["seasonNo"] == 0
    assert project(grouped, isolated) == isolated
    manual.undecorate(isolated)
    assert isolated["items"] == anthology["items"]

    # Isolation must not redirect an already-owned title or an ongoing watch.
    library = private / "library.json"
    blocked = {"38": "分篇集号需要核对"}
    put(library, dict(blocked=blocked))
    assert project(compile_plan())["items"][0]["auditOnly"]
    put(library, dict(blocked=blocked, library={"38": {"season": 1}}))
    assert not project(compile_plan())["items"][0].get("auditOnly")
    put(library, dict(blocked=blocked))
    for ongoing in (dict(waiting={"38": {}}), dict(jobs={"38": {"auto": True}})):
        put(personal, ongoing)
        assert not project(compile_plan())["items"][0].get("auditOnly")
    put(personal, state)
    put(library, {})

    db = compile_plan()
    guarded = {"manual": {"files": [files[0]]}}
    assert ids[0] not in compile_plan(records=guarded)["files"]
    active = audit.materialize({"38": base}, db, manual.Inventory(), guarded)
    assert {audit.uid(v) for v in active[target]} == {ids[1], ids[2]}
    retarget = deepcopy(plan)
    retarget["files"][ids[0]].update(status="known", target="38")
    with check.assertRaises(Reject):
        compile_plan(retarget, prior=db)
    assert db["files"][ids[0]]["target"] == target

    # Multiple encodes remain available. Episodes, shared URLs and works are unique.
    page = project(db)
    assert project(db, page) == page
    existing, added = page["items"]
    assert added["auditOnly"] and added["seasonNo"] == 2
    assert added["audit"]["count"] == 3 and added["audit"]["complete"]
    assert added["coverage"] == [1, 2] and added["shareCount"] == 2
    assert existing["coverage"] == [1, 2] and existing["audit"]["episodes"] == [2]
    assert existing["seriesKey"] == added["seriesKey"]
    assert page["discovery"]["review"][0]["remainingFiles"] == 1
    assert page["discovery"]["audit"]["files"] == 5
    assert page["discovery"]["audit"]["extra"] == 1
    assert page["discovery"]["audit"]["pending"] == 1
    # A future weekly catalog may already include the new AniList ID.
    later = deepcopy(original)
    later["items"].append(
        dict(base, id=40, ids=[int(aid), 333, 40, "tv/999"], infoOnly=True)
    )
    merged = project(db, later)
    assert [row["id"] for row in merged["items"]] == [38, 40]
    assert merged["items"][1]["auditOnly"] and merged["items"][1]["coverage"] == [1, 2]
    assert project(db, merged) == merged

    def publish(commit):
        importer.publish(
            db, deepcopy(original), snapshot, {}, manual.Inventory(), commit
        )

    publish(False)
    assert not ledger.exists() and public.read_bytes() == before
    put(private / "series.json", dict(snapshot, at=1235))
    with check.assertRaises(Reject):
        publish(True)
    put(private / "series.json", snapshot)
    with (
        patch.object(manual, "ledger", return_value=guarded),
        check.assertRaises(Reject),
    ):
        publish(True)
    with patch.object(match, "catalog", side_effect=RuntimeError("bad index")):
        with check.assertRaises(RuntimeError):
            publish(True)
    assert not ledger.exists() and public.read_bytes() == before
    assert not (site / "catalog.js.gz").exists()
    publish(True)
    assert audit.load() == db
    assert audit.reserved() == {manual.file_key(f) for f in files[:5]}
    payload = public.read_bytes()
    assert gzip.decompress((site / "catalog.js.gz").read_bytes()) == payload
    for secret in (
        first,
        second,
        a,
        b,
        folder,
        files[0]["name"],
        ids[0],
        files[0]["fp"],
        "auditProof",
    ):
        assert secret.encode() not in payload
    idx = match.catalog()
    assert idx[target]["auditEpisodes"] == [1, 2]
    assert idx[target]["auditProof"] == {
        a: {files[0]["fp"]: 1, files[1]["fp"]: 1},
        b: {files[2]["fp"]: 2},
    }
    assert [x["quark"] for x in idx["38"]["candidates"]] == [first, second]
    assert idx["38"]["auditOnlyCodes"] == [b]
    assert personal.read_bytes() == queue_before
    for ongoing in (dict(waiting={"38": {}}), dict(jobs={"38": {"auto": True}})):
        put(personal, ongoing)
        current = match.catalog()
        assert not current["38"].get("auditProof")
        assert [x["quark"] for x in current["38"]["candidates"]] == [first]
        assert match.read(personal) == ongoing
    put(personal, state)

    def remaining(partial=False):
        shown = [dict(id=key, available=True) for key in ids]
        return audit.inspect(shown, {}, idx, {}, manual.Inventory(), partial)

    assert [r["id"] for r in remaining()] == [ids[6]]
    assert remaining()[0]["reviewNote"] == "参考目录编号"
    assert len(remaining(partial=True)) == len(files)

    # Changed sizes and unreadable subtrees revoke access without erasing prior decisions.
    changed = deepcopy(files)
    changed[0]["size"] += 1
    scan(a, changed)
    scan(b, partial=True)
    idx = match.catalog()
    assert idx[target]["auditProof"] == {a: {files[1]["fp"]: 1}}
    assert idx[target]["auditEpisodes"] == [1]
    restricted = project(db, page)
    assert restricted["items"][1]["coverage"] == [1]
    assert not restricted["items"][1]["audit"]["complete"]
    assert restricted["discovery"]["audit"]["unavailable"] >= 3
    assert audit.load() == db
    scan(a)
    scan(b)
    assert project(db, restricted) == page
    assert personal.read_bytes() == queue_before

    # Losing the original review row alone does not discard a valid signed-off binding.
    refreshed = project(db, page, dict(at=1235, review=[], reviewEvidence={}))
    assert refreshed["items"] == page["items"]
    assert refreshed["discovery"]["audit"]["files"] == 5
    put(ledger, dict(version=99, files={}))
    with check.assertRaises(ValueError):
        audit.load()


if __name__ == "__main__":
    if "--fixture" in sys.argv:
        blocked = Mock(
            side_effect=AssertionError("unexpected provider or transfer process")
        )
        with (
            patch("socket.socket.connect", blocked),
            patch("subprocess.Popen", blocked),
            redirect_stdout(io.StringIO()),
        ):
            exercise()
        blocked.assert_not_called()
    else:
        unittest.main()

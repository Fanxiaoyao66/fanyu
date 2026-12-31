"""Join private directory evidence to platform identities. Never interact with the download queue."""

from pathlib import Path
import sys, os, collections, datetime, re, time, fcntl, json, hashlib
from shelf_match import PR, DATA, read as load
from shelf_links import ref
from shelf_crawl import HOME, sources as links, kind
from shelf_episodes import season_hints, epnum
from shelf_build import fetch_info
from shelf_seasons import local_numbers, marked_seasons, identity_patches
import shelf_companions as extras
import shelf_review as triage

META = DATA / "anime-meta"
sys.path.insert(0, str(Path(__file__).resolve().parent / "metadata"))
import match as M, sources as S, publish

out = PR / "series.json"
tv = {"TV", "ONA", "TV_SHORT", "WEB"}
NO = re.compile(
    r"漫画|漫畫|配音花絮|真人|実写|live.?action|电视剧|日剧|舞台剧|訪談|访谈|花絮|剧透|音轨|音声|字幕包|字幕档|字[体體]|特報|予告|預告|预告|映像特典|宣传片|菜单|無字幕特典|(?<![A-Z])(?:NCOP|NCED|OPED|MENU|CM|PV|MV|EXTRAS?|CREDITLESS|FONTS?|SAMPLES?|TRAILER|BONUS|INTERVIEW|MAKING|PREVIEW|PROMO)(?![A-Z])",
    re.I,
)
FILM = extras.MOVIE
OVA = re.compile(r"(?<![a-z])(?:ova|oad|oda)(?![a-z])", re.I)
SP = re.compile(
    r"番外|特典|特别篇|特別篇|总集篇|總集篇|小剧场|(?<![a-z])(?:SPs?|SPECIALS?|MiniAnime)(?![a-z])",
    re.I,
)
YEAR = re.compile(r"(?<!\d)((?:19|20)\d\d)(?=[年. /_-]|$)")


def fmt(blob):
    return (
        "MOVIE"
        if FILM.search(blob)
        else "OVA"
        if OVA.search(blob)
        else "SPECIAL"
        if SP.search(blob)
        else "TV"
    )


@M.functools.lru_cache(None)
def tm_seasons(code):
    p = META / "cache" / ("tv_" + code + ".json")
    return (
        {sn: count for sn, date, count in load(p).get("seasons", []) if count}
        if p.is_file()
        else {}
    )


def season(q):
    r = q.get("route", "")
    s = re.search(r"/season/(\d+)", r)
    if s and (
        int(s[1]) > 1
        or "/episode/" in r
        and re.search("部分|クール|Part|下半|后半|後半", q["cn"] + " " + q["jp"], re.I)
    ):
        return int(s[1])
    return q.get("sn") or 1


def valid(q, al):
    if not q.get("al") or not q.get("mal") or not q.get("cn") and not q.get("jp"):
        return False
    a = al.get(str(q["al"]), {})
    if (
        not a
        or a["mal"]
        and a["mal"] != q["mal"]
        or not q.get("date")
        or q["date"][:10] > datetime.date.today().isoformat()
    ):
        return False
    if a["status"] in ("NOT_YET_RELEASED", "CANCELLED"):
        return False
    if a.get("year") and q["date"][:4] != a["year"]:
        return False
    if q.get("platform") == 3 and a["fmt"] in tv:
        return False
    return True


def titles(q):
    names = [q.get("cn"), q.get("jp"), q.get("title")] + q.get("alias", [])[:24]
    return {
        M.norm(v)
        for v in names
        if v and len(M.norm(v)) >= (3 if re.search("[一-龥ぁ-ヿ]", v) else 6)
    }


def hints(path):
    for part in reversed(path.split("/")):
        sns = set(season_hints(part)) | marked_seasons(part)
        if sns:
            return next(iter(sns)) if len(sns) == 1 else -1
    return 0


def units(data):
    for path, rows in data["folders"].items():
        if NO.search(path):
            continue
        parts = path.split("/")
        # The outer share name often describes the latest season only.
        inner = "/".join(parts[1:]) if len(parts) > 1 else path
        ps = hints(inner)
        y = next(
            (
                m[1]
                for p in reversed(inner.split("/"))
                if (m := YEAR.search(p)) and int(m[1]) <= datetime.date.today().year
            ),
            None,
        )
        group = collections.defaultdict(list)
        for n, size in rows:
            if size < 5000000 or NO.search(n) or not kind(n):
                continue
            fs = hints(n)
            if fs < 0 or fs and ps > 0 and ps != fs:
                continue
            typ = fmt(inner + " " + n)
            if typ == "TV" and not epnum(n):
                continue
            group[typ, fs or max(0, ps)].append((n, size))
        for (typ, sn), files in group.items():
            yield path, inner, typ, sn, y, files


def filekey(path, n, size):
    return ref(path + "\0" + n + "\0" + str(size))


def choose(qs, path, inner, typ, sn, y, files, al, infos, direct, owner):
    text = M.norm(inner + " " + files[0][0])
    matches = []
    for k, q in qs.items():
        a = al.get(str(q.get("al")), {})
        f = a.get("fmt")
        if not f or (
            typ == "TV"
            and f not in tv
            or typ != "TV"
            and typ != f
            and not (typ == "SPECIAL" and f == "OVA")
        ):
            continue
        if typ == "TV" and (sn and sn != season(q) or not sn and not y):
            continue
        # A part of a season is verified by its exact range in segments(), never by the season number alone.
        if (
            typ == "TV"
            and "/episode/" in q.get("route", "")
            and re.search("部分|クール|Part|下半|后半|後半", q["cn"] + " " + q["jp"], re.I)
        ):
            continue
        if y and y != q["date"][:4]:
            continue
        exact = max([len(n) for n in titles(q) if n in text] + [0])
        linked = k in direct
        if not exact:
            continue
        if not linked and not (exact >= 4 and y):
            continue
        if typ != "TV" and (not exact or not y or len(files) != 1 and typ == "MOVIE"):
            continue
        if typ == "TV" and not sn and (not exact or not linked or not y):
            continue
        if typ == "TV" and not y and not (linked and exact and sn):
            continue
        ainfo = infos.get(q.get("al"), {})
        total = ainfo.get("episodes")
        if typ == "MOVIE":
            if kind(files[0][0]) != "video" or files[0][1] < 50000000:
                continue
            pairs = [(1, files[0])]
        else:
            start = re.search("/episode/([0-9]+)", q.get("route", ""))
            offset = int(start[1]) - 1 if start else 0
            if not offset and sn > 1 and total and q.get("route", "").startswith("tv/"):
                history = tm_seasons(q["route"].split("/")[1])
                if all(history.get(i, 0) > 0 for i in range(1, sn)) and history.get(sn) == total:
                    offset = sum(history[i] for i in range(1, sn))
            nums = [(epnum(n), (n, z)) for n, z in files if epnum(n)]
            if typ != "TV" and len(files) == 1 and total == 1:
                nums = [(1, files[0])]
            if not nums:
                continue
            if typ == "TV" and offset:
                nums = local_numbers(nums, total, offset)
                if not nums:
                    continue
            if total and max(i for i, _ in nums) > total and k != owner:
                continue
            if not total and max(i for i, _ in nums) > len(nums) + 30:
                continue
            pairs = [(i, v) for i, v in nums if i > 0 and i <= min(3000, total or 3000)]
            if (
                not pairs
                or typ == "TV"
                and k != owner
                and (not total or len({i for i, v in pairs}) < min(2, total))
            ):
                continue
            if (
                typ == "TV"
                and k != owner
                and not sn
                and (len({i for i, v in pairs}) != total or min(i for i, v in pairs) != 1)
            ):
                continue
        matches.append((k, pairs))
    if len(matches) == 1:
        return matches[0]
    return None


def segments(qs, owner, unit, infos):
    path, inner, typ, sn, y, files = unit
    if typ != "TV" or not sn:
        return []
    root = M.short(qs.get(owner, {}).get("route", ""))
    if not root.startswith("tv/"):
        return []
    parts = {}
    for k, q in qs.items():
        if M.short(q["route"]) != root:
            continue
        r = re.fullmatch("tv/[0-9]+(?:/season/([0-9]+)(?:/episode/([0-9]+))?)?", q["route"])
        if not r or int(r[1] or 1) != sn:
            continue
        if not r[2] and season(q) != sn:
            continue
        a = infos.get(q.get("al"), {})
        if a.get("format") not in tv or not a.get("episodes"):
            continue
        # A numbered sequel (e.g. Oshi no Ko S2) is distinct from a split cour.
        if r[2] and not re.search(
            r"部分|クール|Part|下半|后半|後半", q["cn"] + " " + q["jp"], re.I
        ):
            continue
        first = int(r[2] or 1)
        if first in parts:
            return []
        parts[first] = (k, a["episodes"])
    if 1 not in parts or len(parts) < 2:
        return []
    title = qs[parts[1][0]]
    if y and title["date"][:4] != y:
        return []
    if not any(n in M.norm(inner + " " + files[0][0]) for n in titles(title)):
        return []
    nums = [(epnum(n), (n, z)) for n, z in files if epnum(n)]
    if not nums:
        return []
    start = 1
    hits = []
    for first, (k, count) in sorted(parts.items()):
        if first != start:
            return []
        hits.append((k, [(n - first + 1, v) for n, v in nums if first <= n < first + count]))
        start += count
    if {n for n, v in nums} != set(range(1, start)):
        return []
    return hits


def resolve(snapshots, owners, selected):
    bg = M.archiveindex()
    selected = identity_patches(triage.hydrate(selected, bg))
    pending = collections.defaultdict(list)
    al = S.read("recent.json")
    bytm = collections.defaultdict(set)
    byal = collections.defaultdict(set)
    graph = collections.defaultdict(set)
    for a, v in al.items():
        for parent in v.get("pre", []):
            graph[int(a)].add(parent)
            graph[parent].add(int(a))
    for num, q in bg.items():
        if not valid(q, al):
            continue
        k = str(num)
        byal[q["al"]].add(k)
        if q["route"].startswith("tv/"):
            bytm[M.short(q["route"])].add(k)
    # Include AniList spin-offs and standalone films, but never merge a franchise by title substring alone.
    import duckdb

    con = duckdb.connect(
        str(META / "week.duckdb"),
        read_only=True,
        config={
            "enable_external_access": False,
            "threads": 1,
            "allow_unsigned_extensions": False,
            "memory_limit": "300MB",
        },
    )
    films = {}
    advisory = {}
    wanted = {q.get("al") for q in selected.values()}
    cur = con.execute("select id,payload from public.anilist_catalog")
    while rows := cur.fetchmany(128):
        for code, blob in rows:
            if al.get(str(code), {}).get("fmt") in triage.ai.SIDE:
                payload = json.loads(blob)
                triage.ai.capture(advisory, payload)
                extras.capture(films, payload)
            if int(code) not in wanted:
                continue
            for edge in (json.loads(blob).get("relations") or {}).get("edges", []):
                node = edge.get("node") or {}
                if (
                    node.get("type") == "ANIME"
                    and node.get("id")
                    and edge.get("relationType")
                    in (
                        "SEQUEL",
                        "PREQUEL",
                        "SIDE_STORY",
                        "SPIN_OFF",
                        "PARENT",
                        "ALTERNATIVE",
                        "SUMMARY",
                        "OTHER",
                    )
                ):
                    graph[int(code)].add(int(node["id"]))
    con.close()
    byname = collections.defaultdict(set)
    for k, q in selected.items():
        q["alias"] = bg.get(int(k), {}).get("alias", [])
        for name in titles(q):
            byname[name].add(k)
    found = {}
    review = set()
    meta = {}
    ids = {v.get("al"): k for k, v in selected.items() if v.get("al")}
    pools = {}
    needed = set()
    for code, snap in snapshots.items():
        owner = owners.get(code)
        q = selected.get(owner)
        if not q:
            raw = source_rows.get(code, {})
            choices = byname[M.norm(raw.get("name", ""))]
            if len(choices) == 1:
                owner = next(iter(choices))
                q = selected[owner]
        if not q:
            strong = {
                k
                for k, v in bg.items()
                if raw.get("name")
                and M.norm(raw["name"]) in {M.norm(v["cn"]), M.norm(v["jp"])}
                and valid(v, al)
                and v.get("route")
                and (
                    not raw.get("tmdb_id")
                    or M.short(v["route"]).split("/")[-1] == str(raw.get("tmdb_id"))
                )
            }
            if len(strong) == 1:
                owner = str(next(iter(strong)))
                q = bg[int(owner)]
            else:
                review.add(triage.identity(pending, code, snap, kind, fmt))
                continue
        direct = {owner}
        if q["route"].startswith("tv/"):
            direct.update(bytm[M.short(q["route"])])
        for a in graph[q.get("al")]:
            direct.update(byal[a])
        pool = set(direct)
        for k in direct:
            for a in graph.get(bg.get(int(k), {}).get("al"), []):
                pool.update(byal[a])
        qs = {k: selected.get(k, bg.get(int(k))) for k in pool if int(k) in bg}
        qs = {k: v for k, v in qs.items() if valid(v, al) and ids.get(v["al"], k) == k}
        pools[code] = owner, direct, qs
        needed.update(v["al"] for v in qs.values())
    infos = fetch_info(needed)
    for code, (owner, direct, qs) in pools.items():
        parent = selected.get(owner, bg[int(owner)])
        root = M.short(parent["route"]) if parent["route"].startswith("tv/") else "bg/" + owner
        if M.norm.cache_info().currsize > 85000:
            M.norm.cache_clear()
        for path, inner, typ, sn, y, files in units(snapshots[code]):
            if snapshots[code].get("partial"):
                if typ != "TV" or sn and sn != season(parent):
                    review.add(triage.note(pending, owner, sn, code, path, typ, files))
                continue
            split = segments(qs, owner, (path, inner, typ, sn, y, files), infos)
            if split:
                for key, pairs in split:
                    if key not in selected:
                        meta[key] = dict(qs[key], sn=sn)
                    item = found.setdefault(key, dict(root=root, season=sn, refs={}, type="TV"))
                    item["segment"] = True
                    rec = item["refs"].setdefault(code, dict(files={}, eps=[]))
                    for no, (name, z) in pairs:
                        rec["files"][filekey(path, name, z)] = no
                    rec["eps"] = sorted(set(rec["files"].values()))
                continue
            hit = choose(qs, path, inner, typ, sn, y, files, al, infos, direct, owner)
            if not hit and typ == "TV":
                hit = extras.roman_season(qs, direct, root, files, sn, y, infos, epnum)
            if not hit:
                if typ != "TV" or sn and sn != season(parent):
                    review.add(triage.note(pending, owner, sn, code, path, typ, files))
                continue
            k, pairs = hit
            q = qs[k]
            route = q.get("route", "")
            if k not in selected:
                if (
                    not re.fullmatch(
                        r"(?:tv|movie)/[1-9]\d*(?:/season/\d+(?:/episode/\d+)?)?", route
                    )
                    or typ == "TV"
                    and (not route.startswith("tv/") or M.short(route) != root)
                    or typ == "MOVIE"
                    and not route.startswith("movie/")
                ):
                    pending[(owner, sn, "平台编号待核对")].append((code, path, typ, files))
                    review.add((owner, sn, "平台编号待核对"))
                    continue
                if typ == "TV" and (
                    re.search("/season/0(?:/|$)", route)
                    or season(q) > 1
                    and "/season/" not in route
                ):
                    pending[(owner, sn, "分季编号待核对")].append((code, path, typ, files))
                    review.add((owner, sn, "分季编号待核对"))
                    continue
                if typ == "TV" and any(
                    M.short(v["route"]) == root
                    and season(v) == season(q)
                    and v.get("route") == route
                    for v in selected.values()
                ):
                    pending[(owner, sn, "分篇待核对")].append((code, path, typ, files))
                    review.add((owner, sn, "分篇待核对"))
                    continue
                meta[k] = q
            item = found.setdefault(
                k, dict(root=root, season=season(q) if typ == "TV" else 0, refs={}, type=typ)
            )
            rec = item["refs"].setdefault(code, dict(files={}, eps=[]))
            for no, (name, z) in pairs:
                rec["files"][filekey(path, name, z)] = no
            rec["eps"] = sorted(set(rec["files"].values()))
    extras.attach(
        snapshots,
        {c: p for c, p in pools.items() if not snapshots[c].get("partial")},
        selected,
        bg,
        films,
        graph,
        found,
        meta,
        review,
        M,
        S,
    )
    # Refuse duplicate external identities across different releases.
    duplicates = collections.Counter(v["al"] for v in meta.values())
    for k, q in list(meta.items()):
        if duplicates[q["al"]] > 1:
            del meta[k]
            del found[k]
            review.add(("", 0, "同名版本待核对"))
    for k, v in found.items():
        if v.get("type") != "TV":
            continue
        q = meta.get(k) or selected[k]
        if "/season/" in q["route"] and (
            "/episode/" in q["route"]
            and not re.search("/season/1/episode/", q["route"])
            or any(
                w["route"].startswith(q["route"] + "/episode/")
                for w in list(meta.values()) + list(selected.values())
            )
        ):
            v["segment"] = True
    ok = {(v["root"], v["season"]) for v in found.values() if v["type"] == "TV"}
    review = {
        r
        for r in review
        if not (
            r[2] == "季度待核对"
            and r[0] in selected
            and (M.short(selected[r[0]]["route"]), r[1]) in ok
        )
    }
    cleaned, partial = triage.refine(
        review,
        pending,
        snapshots,
        pools,
        selected,
        bg,
        films,
        graph,
        found,
        meta,
        M,
        S,
        infos,
        al,
        epnum,
    )
    suggestions = triage.ai.context(
        review, pending, selected, bg, al, infos, pools, graph, advisory
    )
    return found, meta, review, (cleaned, partial, selected, infos, al, suggestions)


def enrich(meta, prior):
    import shelf_evidence, semantic as E

    ver = S.read("versions.json")
    al = S.read("recent.json")
    mal = S.read("mal.json")
    if not meta:
        return dict(records={}, sem={})
    for code, days in [("bg_", 14), ("tv_", 7), ("movie_", 7)]:
        targets = (
            {code + k for k in meta if not meta[k].get("localOnly")}
            if code == "bg_"
            else {
                M.short(q["route"]).replace("/", "_")
                for q in meta.values()
                if q["route"].startswith(code[:-1] + "/")
            }
        )
        oldest = lambda f: (
            (S.CACHE / (f + ".json")).stat().st_mtime if (S.CACHE / (f + ".json")).exists() else 0
        )
        for f in sorted(targets, key=oldest)[:80]:
            if S.fetch(f, days) in ("401", "403", "429"):
                break
    W = shelf_evidence.collect(meta)
    V = E.V
    np = E.np
    sem = {}
    todo = {}
    sigs = {}
    for k, q in meta.items():
        docs = list(V.documents(q))
        sig = hashlib.sha256(repr((W[k], docs, E.MODEL)).encode()).hexdigest()
        old = prior.get("sem", {}).get(k, {})
        if old.get("signature") == sig:
            sem[k] = old
        else:
            todo[k] = docs
            sigs[k] = sig
    if todo:
        V.load_model()
        anchors = np.concatenate(
            [V.embed([r[1] for r in E.RULES[j : j + 32]]) for j in range(0, len(E.RULES), 32)],
            axis=0,
        ).T.copy()
        V.prepare(todo, loaded=True)
        db = V.database()
        cache = {
            k: np.frombuffer(b, dtype="<f2") for k, b in db.execute("select k,vec from vectors")
        }
        db.close()
        for k, docs in todo.items():
            sem[k] = dict(E.classify(meta[k], W[k], docs, cache, anchors), signature=sigs[k])
    records = {k: publish.compile_record(q, mal, al, sem, ver, 0.96) for k, q in meta.items()}
    extras.local_ids(meta, records)
    return dict(sem=sem, records=records)


def run():
    global source_rows
    import shelf_manual
    lock = open(PR / "series-build.lock", "a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    refresh = open(META / "refresh.lock", "r")
    fcntl.flock(refresh, fcntl.LOCK_SH | fcntl.LOCK_NB)
    catalog_rows = S.catalog()
    source_rows = {}
    urls = links()
    raw = load(DATA / "anime_metadata_v4.json")
    sel = S.read("selected.json")
    owners = {}
    for e in catalog_rows:
        z = raw["records"].get(publish.fingerprint(e), {})
        for u in (e["quark"], *e.get("kdocs_alternates", [])):
            source_rows.setdefault(ref(u), e)
            if z.get("uid"):
                owners[ref(u)] = str(z["bangumi_id"])
    for k, rows in load(PR / "personal.json").get("extraSources", {}).items():
        for u in rows:
            owners.setdefault(ref(u), k)
    inactive = load(HOME / "inactive.json") if (HOME / "inactive.json").exists() else []
    snapshots = {
        code: load(p)
        for code in urls
        if code not in inactive and (p := HOME / (code + ".json")).is_file()
    }
    prior = PR / "series-test.json" if "--test" in sys.argv else out
    last = load(prior) if prior.exists() else {}
    import shelf_audit

    manual = shelf_manual.claims(shelf_manual.ledger())
    audited = shelf_audit.reserved()
    sig = hashlib.sha256(
        repr(
            (
                sorted((k, v["stamp"]) for k, v in snapshots.items()),
                sorted(owners.items()),
                sorted(manual | audited),
                inactive,
                raw["created"],
                datetime.date.today(),
                Path(__file__).stat().st_mtime_ns,
                Path(extras.__file__).stat().st_mtime_ns,
                Path(triage.__file__).stat().st_mtime_ns,
                Path(triage.ai.__file__).stat().st_mtime_ns,
                Path(triage.releases.__file__).stat().st_mtime_ns,
            )
        ).encode()
    ).hexdigest()
    if sig == last.get("signature") and "reviewEvidence" in last and "--force" not in sys.argv:
        return (
            "--publish" in sys.argv
            and out.stat().st_mtime_ns > (PR.parent / "site/catalog.js").stat().st_mtime_ns
        )
    found, meta, review, evidence = resolve(snapshots, owners, sel)
    extras.reserve_manual(found, meta, manual | audited)
    more = enrich(meta, last)
    for k, row in list(more.get("records", {}).items()):
        if (
            not row.get("tmdb_id")
            or not row.get("al_id")
            or not row.get("al_genres")
            and not row["ratings"].get("anilist")
        ):
            del found[k]
            del meta[k]
            del more["records"][k]
            review.add(("", 0, "平台资料冲突"))
    for k, r in found.items():
        r["refs"] = {u: z for u, z in r["refs"].items() if u not in inactive}
    cleaned, partial, hydrated, infos, al, options = evidence
    review, summary = triage.finish(
        review, cleaned, partial, found, hydrated, meta, M, infos, al, epnum, options
    )
    result = dict(
        signature=sig,
        at=int(time.time()),
        refs=found,
        selected=meta,
        review=review,
        **summary,
        **more,
    )
    extras.keep_manual_evidence(result, last, manual, snapshots)
    if manual != shelf_manual.claims(shelf_manual.ledger()) or audited != shelf_audit.reserved():
        raise RuntimeError("核对记录已变动，等待下轮重新核对")
    print(
        "inventory",
        len(snapshots),
        "evidence",
        len(found),
        "new",
        len(meta),
        "review",
        len(review),
        flush=True,
    )
    if "--test" in sys.argv:
        print(
            [
                (v["canonical_name"], v["tmdb_route"], len(v["ai_tags"]), v["rating_sources"])
                for v in more.get("records", {}).values()
            ][:35]
        )
        S.save(PR / "series-test.json", result)
    else:
        if last:
            S.save(PR / "series-previous.json", last)
        S.save(out, result)
    return True


if __name__ == "__main__":
    os.umask(0o077)
    if run() and "--publish" in sys.argv:
        import shelf_build

        shelf_build.run()

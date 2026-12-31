"""Join catalog rows to Jellyfin. Internal fields/URLs and user ids never go to the client."""

import json, hashlib, re, unicodedata, collections, datetime, sys
from pathlib import Path
from settings import DATA, PR, DOWNLOADS, CONTAINER, TV, MOV, APP, STORE

SITE = PR.parent / "site"
CTL = str(APP / "quark_worker.py")


def read(p):
    return json.loads(p.read_bytes())


def norm(t):
    return "".join(x for x in unicodedata.normalize("NFKC", str(t or "")).lower() if x.isalnum())


def share(s):
    m = re.fullmatch(
        r"https://pan\.quark\.cn/s/([a-zA-Z0-9]{12})(?:#/list/share/[a-zA-Z0-9_-]+)?/?", s or ""
    )
    return m[1] if m else ""


def isolated(x):
    return x.get("manualConfirmed") is True or x.get("auditOnly") is True


def selected_episodes(x):
    if x.get("auditOnly"):
        if "auditEpisodes" in x:
            return x["auditEpisodes"]
        from shelf_links import audit_sources

        return sorted({ep for files in audit_sources(x).values() for ep in files.values()})
    return x["manualEpisodes"]


def catalog():
    raw = read(DATA / "anime_metadata_v4.json")["records"]
    sel = read(DATA / "anime-meta/selected.json")
    idx = {
        str(x["id"]): x
        for x in json.loads((SITE / "catalog.js").read_bytes().split(b"=", 1)[1][:-1])["items"]
    }
    sources = collections.defaultdict(list)
    rows = read(DATA / "anime_catalog_enriched.json")
    for e in rows:
        key = hashlib.sha256((e["name"] + "\0" + e["quark"]).encode()).hexdigest()
        v = raw.get(key, {})
        if v.get("uid") and share(e["quark"]):
            sources[str(v["bangumi_id"])].append(e)
            for link in e.get("kdocs_alternates", []):
                if share(link):
                    sources[str(v["bangumi_id"])].append(dict(e, quark=link))
    import shelf_index

    shelf_index.private(idx, sel, sources, rows)
    groups = collections.defaultdict(list)
    boundaries = collections.defaultdict(set)
    for id, x in idx.items():
        r = x["ids"][3] or ""
        m = re.fullmatch(r"(tv|movie)/(\d+)(?:/season/(\d+)(?:/episode/(\d+))?)?", r)
        x["movie"] = bool(m and m[1] == "movie" or not m and x["fmt"] == "MOVIE")
        x["tid"] = m[2] if m else None
        x["sn"] = int(m[3]) if m and m[3] is not None else 1
        x["first"] = int(m[4]) if m and m[4] else 1
        x["sourceSn"] = 0 if x.get("verifiedExtra") else int(sel.get(id, {}).get("sn") or 0)
        x["season"] = x["sourceSn"] or x["sn"]
        x["end"] = None
        x["candidates"] = sources[id]
        x["names"] = {norm(n) for n in [x["n"], x["j"], *x["alt"]] if norm(n)}
        if isolated(x):
            # Keep the previous split point without matching this release by TMDB alone.
            prior = x.get("audit", {}).get("base", {})
            if prior.get("infoOnly") and x["tid"] and not x["movie"] and x["sn"] == 1:
                boundaries[x["tid"]].add(x["first"])
            x.update(
                movie=x["fmt"] == "MOVIE",
                sn=x["seasonNo"],
                season=x["seasonNo"],
                first=1,
                end=x["ep"],
                sourceSn=0,
                tid=None,
                names=set(),
            )
            if x.get("auditOnly"):
                x.pop("auditEpisodes", None)
                x["auditEpisodes"] = selected_episodes(x)
            continue
        if not x["movie"] and x["tid"]:
            cf = DATA / "anime-meta/cache" / ("tv_" + x["tid"] + ".json")
            info = read(cf) if cf.is_file() else {}
            seasons = {n: count for n, date, count in info.get("seasons", []) if n > 0}
            x["tm_seasons"] = seasons
            if id == "100403":
                x["ep"] = 12  # Regular run plus separate episode 0.
            if id == "551918" or (x["tid"] == "45790" and x["sn"] == 6 and x.get("ep") == 1):
                x["ep"] = seasons.get(6) or 24
                x["st"] = "RELEASING"
        if x["tid"] and not x["movie"]:
            groups[x["tid"]].append(x)
    for tid, rows in groups.items():
        absolute = sorted({1} | boundaries[tid] | {r["first"] for r in rows if r["sn"] == 1})
        for x in rows:
            x["season"] = x["sourceSn"] or x["sn"]
            if x.get("segment"):
                x["season"] = x["sourceSn"] = x["sn"]
                if x.get("ep"):
                    x["end"] = x["first"] + x["ep"] - 1
                continue
            if x["sn"] == 1:
                nxt = next((a for a in absolute if a > x["first"]), 0)
                if nxt:
                    x["end"] = nxt - 1
                if x["first"] > 1 and x["sourceSn"] < 2 and not x.get("infoOnly"):
                    x["season"] = absolute.index(x["first"]) + 1
            if x["sn"] > 1:
                x["season"] = x["sn"]
    if "472741" in idx and not isolated(idx["472741"]):
        idx["472741"]["season"] = 3
    if any(x.get("segment") for x in idx.values()):
        from shelf_segments import bind_folders
        p = PR / "library.json"
        if p.is_file():
            bind_folders(idx, read(p).get("library", {}))
    return idx


def user(e):
    d = e.get("UserData") or {}
    return (
        bool(d.get("Played")),
        bool(d.get("PlaybackPositionTicks") or d.get("PlayCount") or d.get("Played")),
        str(d.get("LastPlayedDate") or "")[:10],
    )


def provider(e):
    return str((e.get("ProviderIds") or {}).get("Tmdb") or "")


def mapped(idx, movies, series, episodes, player=None):
    data = {}
    extra = []
    matched = set()
    titles = {}
    resume = {}
    bymovie = collections.defaultdict(list)
    byshow = collections.defaultdict(list)
    eps = collections.defaultdict(dict)
    for k, x in idx.items():
        if x["tid"]:
            (bymovie if x["movie"] else byshow)[x["tid"]].append((k, x))

    files = {}

    def link(row, number, season=0):
        u = row.get("UserData") or {}
        return dict(
            id=row["Id"],
            ep=number,
            sn=season,
            title=(row.get("Name") or "")[:140],
            done=bool(u.get("Played")),
            at=u.get("LastPlayedDate") or "",
            pos=int(u.get("PlaybackPositionTicks") or 0),
            duration=int(row.get("RunTimeTicks") or 0),
        )

    def save(k, item):
        if k not in data or (item["done"], item["count"], item.get("start", False)) > (
            data[k]["done"],
            data[k]["count"],
            data[k].get("start", False),
        ):
            data[k] = item
            if player is None:
                return
            if item["movie"]:
                parts = [link(v, 0)]
            elif "seasons" in item:
                parts = [
                    files[v["Id"], ss, no]
                    for ss in sorted(item["seasons"])
                    for no in sorted(eps[v["Id"], ss])
                ]
            else:
                parts = [
                    dict(files[v["Id"], item["season"], e[1]], ep=e[0]) for e in item["episodes"]
                ]
            player[str(k)] = dict(
                title=(idx.get(k) or {}).get("n") or v.get("Name", ""),
                movie=item["movie"],
                parts=parts,
            )

    manual = {}
    for key, row in idx.items():
        if isolated(row):
            from shelf_jobs import manual_folder

            manual[manual_folder(row)] = (key, row)

    def exact(item, is_movie):
        path = Path(item.get("Path") or "")
        folder = path.parent.name if is_movie else path.name
        hit = manual.get(folder)
        if hit and hit[1]["movie"] == is_movie:
            return [hit]
        if re.search(r"\[Fanyu-[a-f0-9]{16}\]$", folder):
            return []
        return None

    for v in movies:
        if v.get("IsVirtualItem"):
            continue
        done, start, day = user(v)
        name = v["Name"]
        year = str(v.get("ProductionYear") or "")
        specific = exact(v, True)
        rows = bymovie[provider(v)] if specific is None else specific
        if specific is None and not rows and not provider(v):
            stripped = re.sub(r"^\d{4}\.\d{1,2}\s*", "", name)
            rows = [
                (k, x)
                for k, x in idx.items()
                if x["movie"]
                and norm(stripped) in x["names"]
                and (not year or not x["year"] or x["year"] == year)
            ]
        if len(rows) > 1:
            rows = [(k, x) for k, x in rows if norm(name) in x["names"]]
        if len(rows) == 1:
            k = rows[0][0]
        else:
            k = "m" + hashlib.sha256(v["Id"].encode()).hexdigest()[:18]
        save(k, dict(done=done, start=start, day=day, count=int(done), total=1, movie=True))
        extra.append(dict(key=k, n=name, year=year))
    series_folders = {show["Id"]: Path(show.get("Path") or "").name for show in series}
    episode_roots = collections.defaultdict(set)
    def episode_root(row):
        folder = Path(row.get("Path") or "").parent
        if re.fullmatch(r"(?i)Season[ ._-]*[0-9]+",folder.name):
            return folder.parent.name
        return ""
    for v in episodes:
        sn, no = v.get("ParentIndexNumber"), v.get("IndexNumber")
        if sn is None or sn < 0 or not no or no < 1 or v.get("IsVirtualItem"):
            continue
        group = eps[v.get("SeriesId"), sn]
        done, start, day = user(v)
        origin = episode_root(v)
        expected_folder = series_folders.get(v.get("SeriesId"),"")
        if origin and origin != expected_folder and (re.search(r"\[Fanyu-[a-f0-9]{16}\]$", origin) or expected_folder in manual):
            continue
        for n in range(no, min(no + 25, max(no, v.get("IndexNumberEnd") or no) + 1)):
            if origin: episode_roots[v.get("SeriesId"),sn,n].add(origin)
            if player is not None:
                addr = (v.get("SeriesId"), sn, n)
                candidate = link(v, n, sn)
                if addr not in files or candidate["at"] > files[addr]["at"]:
                    files[addr] = candidate
            titles[v.get("SeriesId"), sn, n] = (v.get("Name") or "")[:100]
            pos = (v.get("UserData") or {}).get("PlaybackPositionTicks") or 0
            if pos and v.get("RunTimeTicks"):
                resume[v.get("SeriesId"), sn, n] = min(
                    99, max(1, int(pos * 100 / v["RunTimeTicks"]))
                )
            a, b, c = group.get(n, (False, False, ""))
            group[n] = (a or done, b or start, max(c, day))
    for v in series:
        specific = exact(v, False)
        candidates = byshow[provider(v)] if specific is None else specific
        if specific is None and not candidates:
            candidates = [
                (k, x)
                for k, x in idx.items()
                if not x["movie"]
                and (not x["tid"] or not provider(v))
                and norm(v["Name"]) in x["names"]
            ]
            if len(candidates) != 1:
                continue
        for k, x in candidates:
            if x.get("infoOnly") and not isolated(x) and x["fmt"] in ("SPECIAL", "OVA"):
                continue
            sid = v["Id"]
            sn = x["sn"]
            first = x["first"]
            last = x["end"]
            if (
                sn == 0
                and first == 1
                and not isolated(x)
                and not re.search(r"/episode/1$", x["ids"][3] or "")
            ):
                continue
            if not x.get("segment") and sn == 1 and first > 1 and x["season"] > 1 and eps.get((sid, x["season"])):
                if any(o["sn"] == x["season"] and o["id"] != x["id"] for _, o in candidates):
                    continue
                sn = x["season"]
                first = 1
                last = None
            if not x.get("segment") and sn == 1 and first == 1 and x["sourceSn"] > 1:
                sn = x["sourceSn"]
            if (x.get("segment") or x.get("discovered")) and x.get("ep") and sn > 0:
                last = min(last or 100000, first + x["ep"] - 1)
            if first > 1 or sn == 0:
                last = min(last or 100000, first + (x["ep"] or (1 if sn == 0 else 10000)) - 1)
            if sn > 0 and first == 1 and x["ep"] and len(candidates) > 1 and not last:
                # If Jellyfin joins subsequent cours, never include them in a first-season watch result.
                if any(o["season"] > sn for _, o in candidates):
                    last = x["ep"]
            group = eps.get((sid, sn), {})
            ambiguous = False
            if sn > 1 and x["first"] > 1 and first == 1 and x["ep"] and group:
                from shelf_seasons import local_numbers

                # E13 can be the last local episode AND the start of an absolute range.
                # Assess the whole season, not the overlap of individual episode numbers.
                ambiguous = not local_numbers(list(group.items()), x["ep"], x["first"] - 1)
                if ambiguous:
                    last = x["ep"]
            if first == 1 and sn > 1 and x["first"] > 1 and group and min(group) >= x["first"]:
                first = x["first"]
                last = first + (x["ep"] or 10000) - 1
            rows = {n: v for n, v in group.items() if first <= n <= (last or 100000)}
            if x.get("manualConfirmed"):
                rows = {n: v for n, v in rows.items() if n in x["manualEpisodes"]}
            if not rows:
                continue
            count = sum(d for d, s, t in rows.values())
            started = any(s for d, s, t in rows.values())
            expected = x["ep"] or len(rows)
            if last:
                expected = min(expected, last - first + 1)
            complete = (
                count == len(rows)
                and len(rows) >= expected
                and min(rows) == first
                and max(rows) == first + len(rows) - 1
                and (
                    x["st"] == "FINISHED"
                    or (x["st"] not in ("RELEASING", "NOT_YET_RELEASED") and bool(x["ep"]))
                )
            )
            if x.get("manualConfirmed"):
                expected = len(x["manualEpisodes"])
                complete = count == expected
            epRows = [
                [
                    n - first + 1,
                    n,
                    1 if rows[n][0] else 0,
                    resume.get((sid, sn, n), 0),
                    titles.get((sid, sn, n), ""),
                ]
                for n in sorted(rows)
            ]
            folder = Path((v.get("Path") or "").rstrip("/")).name
            if x.get("segment"):
                roots = {root for n in rows for root in episode_roots.get((sid,sn,n),())}
                if len(roots)==1:
                    folder = next(iter(roots))
                if len(roots)>1 or re.search(r"\[Fanyu-[a-f0-9]{16}\]$", folder):
                    ambiguous = True
                if k in data and data[k].get("folder") != folder:
                    data[k]["mixed"] = ambiguous = True
            save(
                k,
                dict(
                    done=complete,
                    start=started,
                    day=max(t for d, s, t in rows.values()),
                    count=count,
                    total=len(rows),
                    planned=expected,
                    movie=False,
                    episodes=epRows,
                    season=sn,
                    offset=first - 1,
                    folder=folder,
                    mixed=ambiguous,
                ),
            )
            matched.add(sid)
    for v in series:
        if v["Id"] in matched:
            continue
        group = [
            r
            for (sid, sn), season in eps.items()
            if sid == v["Id"] and sn > 0
            for r in season.values()
        ]
        if not group:
            continue
        k = "s" + hashlib.sha256(v["Id"].encode()).hexdigest()[:18]
        count = sum(d for d, s, t in group)
        seasons = {
            sn: [
                [n, n, int(season[n][0]), resume.get((sid, sn, n), 0), titles.get((sid, sn, n), "")]
                for n in sorted(season)
            ]
            for (sid, sn), season in eps.items()
            if sid == v["Id"] and sn > 0
        }
        save(
            k,
            dict(
                done=bool(user(v)[0] and count == len(group)),
                start=any(s for d, s, t in group),
                day=max(t for d, s, t in group),
                count=count,
                total=len(group),
                movie=False,
                seasons=seasons,
            ),
        )
        extra.append(dict(key=k, n=v["Name"], year=str(v.get("ProductionYear") or ""), series=True))
    return data, extra, len(matched)

"""Run the shelf without any remote accounts. External integrations are opt-in."""

import argparse, sys
from settings import MANAGED
from contextlib import ExitStack
import getpass
import hashlib
import gzip
import json
import os
import re
import secrets
import threading
from pathlib import Path
from settings import APP, STORE, SITE, PR, DATA, ADDR, PORT, DOWNLOADS
from shelf_server import PrivateServer, Shelf
from shelf_sync import State
from shelf_match import read
from shelf_index import public


def packed(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c").encode()


def put(path, buf):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(buf)
    os.replace(tmp, path)


def catalog_page():
    """Project only public metadata. Never send the source catalog to the client."""
    facts = read(APP.parent / "catalog/facts.json")
    rows = read(DATA / "anime_catalog_enriched.json")
    byid = {x["id"]: x for x in facts["items"]}
    # Correct only the obsolete platform records in the bundled starter snapshot.
    for key, old, aid, mid, kind, count in (
        (584833, 187217, 198720, 62987, "TV_SHORT", 12),
        (504950, 161410, 179706, 59369, "ONA", 6),
    ):
        row = byid.get(key)
        if row and row["ids"][0] == old and row["ids"][2] == key:
            row["ids"][:2] = [aid, mid]
            row["r"][:2] = [[None, 0, "", "work"] for _ in range(2)]
            row.update(fmt=kind, ep=count, st="FINISHED", t={}, g=[], identityFixed=True)
            if row["r"][2][0]:
                row["s"] = round(10 * row["r"][2][0], 1)
    held = []
    items = {}
    records = {}
    sel = {}
    images = {}
    for row in rows:
        name = row["name"]
        fingerprint = hashlib.sha256((name + "\0" + row["quark"]).encode()).hexdigest()
        x = byid.get(facts["byName"].get(name))
        if not x:
            held.append(name)
            records[fingerprint] = {"hold": True}
            continue
        k = x["id"]
        al, mal, bg, route = x["ids"]
        ratings = {
            p: dict(score=s, n=n, date=d, scope=scope, scale=100 if p == "anilist" else 10)
            for p, (s, n, d, scope) in zip(("anilist", "mal", "bangumi", "tmdb"), x["r"])
        }
        tags = {
            t: dict(conf=conf, evidence=e, group=facts["tagGroups"][t])
            for t, (conf, e) in x["t"].items()
        }
        tv = re.fullmatch(r"(tv|movie)/(\d+)(?:/season/\d+(?:/episode/\d+)?)?", route or "")
        records[fingerprint] = dict(
            uid=f"bgm:{k}",
            al_id=al,
            mal_id=mal,
            bangumi_id=bg,
            tmdb_route=route,
            tmdb_id=int(tv[2]) if tv else None,
            media_type=tv[1] if tv else None,
            canonical_name=name,
            year=x["year"],
            date=x["date"],
            combined=x["s"],
            reliability=x["c"],
            match_confidence=x["conf"],
            content=dict(
                level=x["lvl"],
                flags=x["flags"],
                mask=x["mask"],
                welfare=x["wt"],
                disputed=x["disputed"],
            ),
            ai_inputs=x["read"],
            ai_tags=tags,
            al_genres=x["g"],
            ratings=ratings,
            sequel=x["seasonNo"] > 1,
            rating_sources=sum(
                bool(r["score"] and r["n"] and r["scope"] == "work") for r in ratings.values()
            ),
        )
        if k in items:
            if name != items[k]["n"]:
                items[k]["alt"].append(name)
            continue
        poster = ""
        url = row.get("poster") or ""
        if re.fullmatch(
            r"https://(?:image\.tmdb\.org|s4?\.anilist\.co)/[a-zA-Z0-9_./-]+\.(?:jpg|jpeg|png|webp)",
            url,
        ):
            poster = hashlib.sha256(url.encode()).hexdigest()[:24]
            images[poster] = url
        sel[str(k)] = {"sn": x["seasonNo"]}
        items[k] = dict(
            x,
            n=name,
            j=row.get("original_name") or "",
            alt=[],
            poster=poster,
            cast=[],
            studio=[],
            intro="",
            source="",
        )
    if not items:
        raise ValueError(
            "No titles matching the starter index. Run the metadata pipeline for custom catalogs."
        )
    metrics = dict(entries=len(rows), matched=len(rows) - len(held), hold=len(held))
    page = public(
        dict(
            time=facts["time"],
            tagGroups=facts["tagGroups"],
            items=list(items.values()),
            hero={},
            metrics=metrics,
            pending=held,
        ),
        {},
        sel,
        set(),
    )
    page["images"] = images
    page["starter"] = True
    put(DATA / "anime-meta/selected.json", packed(sel))
    put(
        DATA / "anime_metadata_v4.json",
        packed(
            dict(
                schema=4, records=records, metrics=page["metrics"], created=facts["time"], starter=True
            )
        ),
    )
    buf = b"window.SHELF=" + packed(page) + b";"
    put(SITE / "catalog.js.gz", gzip.compress(buf, compresslevel=5, mtime=0))
    put(SITE / "catalog.js", buf)


def initialize():
    os.umask(0o077)
    for folder in (
        PR,
        SITE / "p",
        DATA / "anime-meta/cache",
        STORE / "transfer/cache",
        STORE / "inventory",
    ):
        folder.mkdir(parents=True, exist_ok=True)
    if not (PR / "access.key").exists():
        with (PR / "access.key").open("x") as f:
            f.write(secrets.token_urlsafe(32) + "\n")
    if not (PR / "personal.json").exists():
        put(PR / "personal.json", packed(dict(manual={}, jobs={})))
    if MANAGED:
        from kdocs_catalog import initialize as initialize_history

        initialize_history()
    catalog = DATA / "anime_catalog_enriched.json"
    if not catalog.exists():
        seed = Path(os.getenv("FANYU_CATALOG", APP.parent / "catalog/catalog_enriched.json"))
        rows = read(seed)
        for row in rows:
            row["quark"] = row.get("quark") or row.get("link") or ""
        put(catalog, packed(rows))
    if not (SITE / "catalog.js").exists():
        overlay = DATA / "anime_metadata_v4.json"
        if overlay.exists() and not read(overlay).get("starter"):
            raise RuntimeError("Build the full catalog with server/shelf_build.py first.")
        catalog_page()
    elif (PR / "series.json").is_file():
        from shelf_segments import refresh

        refresh()


def create_login():
    dest = Path(os.environ["CREDENTIALS_DIRECTORY"])
    dest.mkdir(parents=True, exist_ok=True, mode=0o700)
    password = getpass.getpass("番屿远程密码 (12–128 字符) ")
    if not 12 <= len(password) <= 128 or password != getpass.getpass("确认密码 "):
        raise SystemExit("密码长度不符合要求或两次输入不同")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=32768, r=8, p=1, dklen=32, maxmem=67108864)
    put(dest / "login", packed({"salt": salt.hex(), "digest": digest.hex()}))


def serve():
    initialize()
    state = State()
    with ExitStack() as stack:
        if MANAGED:
            from management import ManagedShelf, Manager

            manager = Manager(state)
            state.manager = manager
        server = stack.enter_context(PrivateServer((ADDR, PORT), ManagedShelf if MANAGED else Shelf))
        if MANAGED:
            server.manager = manager
            manager.jobs.start()
            stack.callback(manager.jobs.stop)
        server.state = state
        from settings import JELLYFIN

        if JELLYFIN:
            import shelf_player

            threading.Thread(target=shelf_player.expire, daemon=True).start()
            stack.callback(shelf_player.shutdown)
        if not MANAGED and os.getenv("FANYU_REMOTE_HOST"):
            from remote.shelf_remote import endpoint

            remote = stack.enter_context(endpoint())
            remote.state = state
            threading.Thread(target=remote.serve_forever, daemon=True).start()
            stack.callback(remote.shutdown)
        for target in [state.feed] + ([state.work, state.work] if DOWNLOADS else []):
            threading.Thread(target=target, daemon=True).start()
        access = "使用网页管理密码登录" if MANAGED else f"个人片库密钥保存在 {PR / 'access.key'}"
        print(f"番屿 · Fanyu  {ADDR}:{server.server_port}  |  {access}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            if not MANAGED or not state.busy:
                state.jf.logout()
    if MANAGED and manager.restarting:
        os.execv(sys.executable, [sys.executable, *sys.argv])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--init", action="store_true", help="Initialize private files without serving HTTP"
    )
    parser.add_argument(
        "--set-password", action="store_true", help="Set the optional mTLS gateway password"
    )
    opts = parser.parse_args()
    os.umask(0o077)
    if opts.set_password:
        create_login()
    elif opts.init:
        initialize()
    else:
        serve()

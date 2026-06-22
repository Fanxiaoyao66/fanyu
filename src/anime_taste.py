#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""anime-taste runtime CLI -- the entry point an AI agent (or cron) drives.

  taste-data            dump the tag fingerprint of everything you've watched
                        (raw material for the AI to BUILD your taste_profile.json)
  recommend [genre] [N] recommend N picks now, by taste (+optional free-text genre)
  weekly                pick a per-cluster mix, notify, remember (for cron)
  watch [--init]        poll the taste source; when a show is freshly finished &
                        ended, push similar picks (for cron; --init sets the baseline)
  find <title>          search the catalog by name -> JSON candidates (for "I want X")
  dl <num...>           map reply numbers from the last push -> {name, link}
  block <name...>       never recommend these again

Add --dry to print instead of notifying (and not write state).
Delivery + poster grid + taste source are all config-driven (config.json).
"""
import sys, os, re, json, time, subprocess, urllib.request, urllib.parse, datetime as dt

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from taste_core import (load_config, load_json, save_json, norm, is_sequel,  # noqa: E402
                        make_scorer, watched_names, make_excluder, quality_value)

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

DRY = "--dry" in sys.argv
AUTH = 'MediaBrowser Client="anime-taste", Device="cron", DeviceId="anime-taste-rt", Version="1.0"'

_FLAGS_WITH_VALUE = {"--config", "--top"}


def positional(argv):
    """Return non-flag args, dropping flags and the values of value-taking flags."""
    out, skip = [], False
    for a in argv:
        if skip:
            skip = False
            continue
        if a in _FLAGS_WITH_VALUE:
            skip = True
            continue
        if a.startswith("--"):
            continue
        out.append(a)
    return out


ARGS = []  # positional args after the command, set in main()


# ---------- taste source ----------
def jf_req(cfg, path, token=None, body=None, method="GET", _tries=6):
    base = cfg["taste_source"]["jellyfin"]["url"].rstrip("/")
    h = {"X-Emby-Authorization": AUTH, "Content-Type": "application/json"}
    if token:
        h["X-Emby-Token"] = token
    data = json.dumps(body).encode() if body is not None else None
    last = None
    for _i in range(_tries):  # transient Jellyfin 401/restart -> retry before giving up
        try:
            r = urllib.request.Request(base + path, data=data, headers=h, method=method)
            with urllib.request.urlopen(r, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            last = e
            if _i < _tries - 1:
                time.sleep(min(5 * (_i + 1), 30))
    raise last


def jf_auth(cfg):
    jf = cfg["taste_source"]["jellyfin"]
    a = jf_req(cfg, "/Users/AuthenticateByName", body={"Username": jf["user"], "Pw": jf["password"]}, method="POST")
    return a["AccessToken"], a["User"]["Id"]


def get_watched(cfg):
    """Return {series:[...], movies:[...]} from the live taste source or watched.json."""
    if cfg.get("taste_source", {}).get("type") == "jellyfin":
        try:
            token, uid = jf_auth(cfg)
            jf = cfg["taste_source"]["jellyfin"]
            tv_types = set(jf.get("tv_library_types", ["tvshows"]))
            out = {"series": [], "movies": []}
            for v in jf_req(cfg, "/Users/%s/Views" % uid, token)["Items"]:
                if v.get("CollectionType") not in tv_types:
                    continue
                q = urllib.parse.urlencode({"ParentId": v["Id"], "IncludeItemTypes": "Series",
                                            "Recursive": "true", "Fields": "RecursiveItemCount,ProviderIds",
                                            "Limit": "100000"})
                for it in jf_req(cfg, "/Users/%s/Items?%s" % (uid, q), token)["Items"]:
                    ud = it.get("UserData", {})
                    out["series"].append({"name": it["Name"], "played": ud.get("Played"),
                                          "pct": ud.get("PlayedPercentage"),
                                          "unplayed": ud.get("UnplayedItemCount"),
                                          "total": it.get("RecursiveItemCount"),
                                          "tmdb": it.get("ProviderIds", {}).get("Tmdb")})
            return out
        except Exception as e:
            log(cfg, "taste source (jellyfin) failed: %s -- falling back to watched.json" % e)
    try:
        return load_json(cfg["_paths"]["watched"])
    except Exception:
        return {"series": [], "movies": []}


# ---------- misc ----------
def tz(cfg):
    return dt.timezone(dt.timedelta(hours=8))


def today_str(cfg):
    return dt.datetime.now(tz(cfg)).date().isoformat()


def log(cfg, m):
    line = "%s %s" % (dt.datetime.now(tz(cfg)).strftime("%Y-%m-%d %H:%M:%S"), m)
    print(line, flush=True)


def tmdb_status(cfg, tid):
    key = cfg.get("tmdb", {}).get("api_key")
    if not tid or not key or key == "CHANGE_ME":
        return None
    try:
        u = "https://api.themoviedb.org/3/tv/%s?api_key=%s&language=en" % (tid, key)
        return json.loads(urllib.request.urlopen(u, timeout=20).read().decode()).get("status")
    except Exception:
        return None


# ---------- notification ----------
def _run(args):
    subprocess.run([a for a in args if a is not None], text=True, encoding="utf-8",
                   capture_output=True, timeout=180)


def notify(cfg, message, image=None):
    n = cfg.get("notify", {})
    typ = n.get("type", "none")
    if DRY or typ == "none":
        log(cfg, "[%s] image=%s\n%s" % ("DRY" if DRY else "stdout", image, message))
        return
    if typ == "command":
        cmd = []
        for tok in n.get("command", []):
            if tok == "{message}":
                cmd.append(message)
            elif tok == "{image}":
                if image:
                    cmd.append(image)
            else:
                cmd.append(tok)
        try:
            _run(cmd)
        except Exception as e:
            log(cfg, "notify command failed: %s" % e)
    elif typ == "webhook":
        url = n.get("webhook_url")
        if not url:
            return
        try:
            body = json.dumps({"text": message}).encode()
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=20).read()
        except Exception as e:
            log(cfg, "notify webhook failed: %s" % e)


# ---------- poster grid ----------
_pc = [0]


def _dl_poster(url):
    if not url:
        return None
    try:
        _pc[0] += 1
        p = "/tmp/at_%d_%d.jpg" % (os.getpid(), _pc[0]) if os.name != "nt" \
            else os.path.join(os.environ.get("TEMP", "."), "at_%d_%d.jpg" % (os.getpid(), _pc[0]))
        urllib.request.urlretrieve(url, p)
        return p
    except Exception:
        return None


def make_grid(cfg, items, cols=2):
    if not cfg.get("render", {}).get("poster_grid", True):
        return None
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception:
        return None
    W, H = 320, 480
    fontpath = cfg.get("render", {}).get("font") or ""
    try:
        font = ImageFont.truetype(fontpath, 56) if fontpath else ImageFont.load_default()
    except Exception:
        font = ImageFont.load_default()
    tiles = []
    for i, e in enumerate(items, 1):
        p = _dl_poster(e.get("poster"))
        try:
            img = Image.open(p).convert("RGB").resize((W, H)) if p else Image.new("RGB", (W, H), (40, 40, 40))
        except Exception:
            img = Image.new("RGB", (W, H), (40, 40, 40))
        d = ImageDraw.Draw(img)
        d.rectangle([0, 0, 78, 78], fill=(0, 0, 0))
        d.text((20, 4), str(i), fill=(255, 230, 0), font=font)
        tiles.append(img)
    if not tiles:
        return None
    rows = (len(tiles) + cols - 1) // cols
    grid = Image.new("RGB", (cols * W, rows * H), (18, 18, 18))
    for idx, img in enumerate(tiles):
        r, c = divmod(idx, cols)
        grid.paste(img, (c * W, r * H))
    out = ("/tmp/at_grid_%d.jpg" % os.getpid()) if os.name != "nt" \
        else os.path.join(os.environ.get("TEMP", "."), "at_grid_%d.jpg" % os.getpid())
    grid.save(out, quality=85)
    return out


def build_text(cfg, title, items, profile):
    clusters = profile.get("clusters", {})
    lines = [title, ""]
    for i, e in enumerate(items, 1):
        sc = e.get("al_score") or (round(e["vote"] * 10) if e.get("vote") else "?")
        em = clusters.get(e.get("_cluster", ""), {}).get("emoji", "⭐")
        tags = "/".join((e.get("al_tags") or [])[:3])
        lines.append("%s[%d] %s  (%s) %s" % (em, i, e["name"], sc, tags))
        if e.get("link"):
            lines.append("   %s" % e["link"])
    lines.append("")
    lines.append("Reply with the numbers you want; say 'block <n>' to never see one again.")
    return "\n".join(lines)


# ---------- state ----------
def load_state(cfg):
    p = cfg["_paths"]["state"]
    if os.path.exists(p):
        try:
            s = load_json(p)
            if isinstance(s.get("pushed"), list):
                s["pushed"] = {n: today_str(cfg) for n in s["pushed"]}
            for k, d in (("pushed", {}), ("finished_seen", []), ("blocked", []), ("last_push", [])):
                s.setdefault(k, d)
            return s
        except Exception:
            pass
    return {"pushed": {}, "finished_seen": [], "blocked": [], "last_push": []}


def save_state(cfg, s):
    if DRY:
        return
    save_json(s, cfg["_paths"]["state"])


def recent_pushed(cfg, pushed, repush_days):
    today = dt.datetime.now(tz(cfg)).date()
    out = set()
    for name, d in pushed.items():
        try:
            if (today - dt.date.fromisoformat(d)).days < repush_days:
                out.add(name)
        except Exception:
            out.add(name)
    return out


# ---------- candidate generation ----------
def candidates(cfg, db, profile, watched, blocked=()):
    score = make_scorer(profile)
    names = watched_names(watched, profile) + list(blocked)
    excluded = make_excluder(names)
    out = []
    for e in db:
        if not e.get("matched") or not (e.get("al_tags") or e.get("al_genres")):
            continue
        if excluded(e["name"]):
            continue
        total, cluster, _ = score(e)
        e2 = dict(e)
        e2["_score"] = total
        e2["_cluster"] = cluster
        out.append(e2)
    return out


def push_picks(cfg, title, picks, profile, st, pushed):
    text = build_text(cfg, title, picks, profile)
    grid = make_grid(cfg, picks)
    notify(cfg, text, grid)
    for c in picks:
        pushed[c["name"]] = today_str(cfg)
    st["last_push"] = [{"i": i, "name": c["name"], "link": c.get("link")} for i, c in enumerate(picks, 1)]


# ---------- genre relevance (on-demand) ----------
def genre_relevance(profile, c, query):
    if not query:
        return 0
    syn = profile.get("genre_synonyms", {})
    wants = []
    for k, v in syn.items():
        if k in query:
            wants += v
    cn = " ".join(c.get("genres") or [])
    en = (" ".join(c.get("al_genres") or []) + " " + " ".join(c.get("al_tags") or [])).lower()
    r = 0
    if query in cn:
        r += 2
    for s in wants:
        if s.lower() in en:
            r += 1
    ql = query.lower()
    if len(ql) >= 3 and ql in en:
        r += 1
    return r


# ---------- commands ----------
def cmd_taste_data(cfg):
    """Print the tag fingerprint of watched shows -- what the AI uses to build the profile."""
    db = load_json(cfg["_paths"]["catalog_enriched"])
    watched = get_watched(cfg)
    by_name = {norm(e["name"]): e for e in db if e.get("al_tags")}
    rows, tag_count, gen_count = [], {}, {}
    for s in watched.get("series", []) + watched.get("movies", []):
        if not (s.get("played") or s.get("pct")):
            continue
        e = by_name.get(norm(s.get("name")))
        tags = (e.get("al_tags") if e else []) or []
        gens = (e.get("al_genres") if e else []) or s.get("genres") or []
        weight = 1.0 if s.get("played") else 0.6
        for t in tags:
            tag_count[t] = tag_count.get(t, 0) + weight
        for g in gens:
            gen_count[g] = gen_count.get(g, 0) + weight
        rows.append({"name": s.get("name"), "finished": bool(s.get("played")),
                     "pct": s.get("pct"), "al_score": e.get("al_score") if e else None,
                     "tags": tags[:10], "genres": gens})
    out = {"watched": rows,
           "tag_frequency": dict(sorted(tag_count.items(), key=lambda x: -x[1])),
           "genre_frequency": dict(sorted(gen_count.items(), key=lambda x: -x[1])),
           "note": "Use tag_frequency/genre_frequency + per-show tags to write taste_profile.json. "
                   "High-frequency tags among finished shows = positive weights; ask the user about edge cases."}
    print(json.dumps(out, ensure_ascii=False, indent=1))


def cmd_recommend(cfg):
    raw = list(ARGS)
    n = cfg.get("weekly", {}).get("count", 6)
    kw = []
    for a in raw:
        if a.isdigit():
            n = max(1, min(12, int(a)))
        else:
            kw.append(a)
    query = " ".join(kw).strip()
    db = load_json(cfg["_paths"]["catalog_enriched"])
    profile = load_json(cfg["_paths"]["taste_profile"])
    watched = get_watched(cfg)
    st = load_state(cfg)
    pushed, blocked = st.get("pushed", {}), set(st.get("blocked", []))
    repush = cfg.get("weekly", {}).get("repush_days", 30)
    cands = candidates(cfg, db, profile, watched, blocked)
    recent = recent_pushed(cfg, pushed, repush)
    cands = [c for c in cands if c["name"] not in recent and not is_sequel(c["name"])]
    if query:
        cands = [c for c in cands if genre_relevance(profile, c, query) > 0]
        cands.sort(key=lambda x: (-genre_relevance(profile, x, query), -x["_score"]))
    else:
        cands.sort(key=lambda x: -x["_score"])
    pick = cands[:n]
    if not pick:
        notify(cfg, "No fresh picks matching '%s'. Try another genre word." % (query or "any"))
        return
    title = "Recommended for you%s" % (("  (" + query + ")") if query else "")
    push_picks(cfg, title, pick, profile, st, pushed)
    st["pushed"] = pushed
    save_state(cfg, st)
    log(cfg, "recommend(%s) pushed %d: %s" % (query, len(pick), [c["name"] for c in pick]))


def cmd_weekly(cfg):
    db = load_json(cfg["_paths"]["catalog_enriched"])
    profile = load_json(cfg["_paths"]["taste_profile"])
    watched = get_watched(cfg)
    w = cfg.get("weekly", {})
    st = load_state(cfg)
    pushed, blocked = st.get("pushed", {}), set(st.get("blocked", []))
    cands = candidates(cfg, db, profile, watched, blocked)
    recent = recent_pushed(cfg, pushed, w.get("repush_days", 30))
    cands = [c for c in cands if c["name"] not in recent]
    cands = [c for c in cands if (quality_value(c) or 0) >= w.get("min_score", 63)]
    if w.get("skip_sequels", True):
        cands = [c for c in cands if not is_sequel(c["name"])]
    cands.sort(key=lambda x: -x["_score"])
    by_cl = {}
    for c in cands:
        by_cl.setdefault(c["_cluster"], []).append(c)
    pick = []
    for cl in profile.get("clusters", {}):
        pick += by_cl.get(cl, [])[:w.get("per_cluster", 2)]
    if not pick:
        log(cfg, "weekly: nothing new")
        return
    push_picks(cfg, "This week's anime picks (auto, by your taste)", pick, profile, st, pushed)
    st["pushed"] = pushed
    save_state(cfg, st)
    log(cfg, "weekly pushed %d: %s" % (len(pick), [c["name"] for c in pick]))


def cmd_watch(cfg, init=False):
    db = load_json(cfg["_paths"]["catalog_enriched"])
    profile = load_json(cfg["_paths"]["taste_profile"])
    watched = get_watched(cfg)
    w = cfg.get("weekly", {})
    st = load_state(cfg)
    seen = set(st.get("finished_seen", []))
    pushed, blocked = st.get("pushed", {}), set(st.get("blocked", []))
    fully = [s["name"] for s in watched.get("series", []) if s.get("total") and s.get("unplayed") == 0]
    new_fin = [n for n in fully if n not in seen]
    if init:
        st["finished_seen"] = list(seen | set(fully))
        save_state(cfg, st)
        log(cfg, "watch baseline: %d finished shows" % len(fully))
        return
    if not new_fin:
        st["finished_seen"] = list(seen | set(fully))
        save_state(cfg, st)
        log(cfg, "watch: no newly finished")
        return
    cands = candidates(cfg, db, profile, watched, blocked)
    recent = recent_pushed(cfg, pushed, w.get("repush_days", 30))
    tmdb_by_name = {s["name"]: s.get("tmdb") for s in watched.get("series", [])}
    for n in new_fin:
        status = tmdb_status(cfg, tmdb_by_name.get(n))
        if status not in ("Ended", "Canceled", None):
            log(cfg, "watch: %s still airing (%s), skip" % (n, status))
            continue
        base = norm(n)
        ref = next((e for e in db if e.get("matched") and e.get("al_tags")
                    and (norm(e["name"]) == base or norm(e["name"]).startswith(base))), None)
        rt = set(ref.get("al_tags", [])) if ref else set()
        scored = sorted(((len(rt & set(c.get("al_tags", []))) * 2 + c["_score"] * 0.3, c)
                         for c in cands if c["name"] not in recent), key=lambda x: -x[0])
        sim = [c for _, c in scored[:w.get("similar_n", 3)]]
        if not sim:
            continue
        push_picks(cfg, "You just finished %s -- more like it:" % n, sim, profile, st, pushed)
        for c in sim:
            recent.add(c["name"])
        log(cfg, "watch triggered by %s -> %s" % (n, [c["name"] for c in sim]))
    st["finished_seen"] = list(seen | set(new_fin))
    st["pushed"] = pushed
    save_state(cfg, st)


def cmd_find(cfg):
    q = " ".join(ARGS).strip()
    if not q:
        print(json.dumps([], ensure_ascii=False))
        return
    db = load_json(cfg["_paths"]["catalog_enriched"])
    nq = norm(q)
    scored = []
    for e in db:
        if not e.get("link"):
            continue
        nm = norm(e.get("name") or "")
        on = norm(e.get("original_name") or "")
        s = 0
        if nq and (nm == nq or on == nq):
            s = 100
        elif nq and ((nq in nm) or (on and nq in on)):
            s = 60 + min(len(nq), 30)
        elif nm and len(nm) >= 2 and nm in nq:
            s = 45
        if s:
            scored.append((s, -len(nm), e))
    scored.sort(key=lambda x: (-x[0], x[1]))
    seen, matches = set(), []
    for _, _2, e in scored:
        if e["name"] in seen:
            continue
        seen.add(e["name"])
        matches.append(e)
        if len(matches) >= 8:
            break
    print(json.dumps([{"i": i, "name": e["name"], "year": e.get("year"),
                       "original_name": e.get("original_name"), "link": e.get("link")}
                      for i, e in enumerate(matches, 1)], ensure_ascii=False))


def cmd_dl(cfg):
    nums = [int(re.sub(r"\D", "", a)) for a in ARGS if re.sub(r"\D", "", a)]
    lp = {x["i"]: x for x in load_state(cfg).get("last_push", [])}
    print(json.dumps([lp[n] for n in nums if n in lp], ensure_ascii=False))


def cmd_block(cfg):
    names = list(ARGS)
    st = load_state(cfg)
    bl = set(st.get("blocked", [])) | set(names)
    st["blocked"] = sorted(bl)
    save_state(cfg, st)
    print("blocked now (%d): %s" % (len(st["blocked"]), st["blocked"]))


def main():
    global ARGS
    argv = sys.argv[1:]
    cfg_path = None
    for i, a in enumerate(argv):
        if a == "--config" and i + 1 < len(argv):
            cfg_path = argv[i + 1]
    cfg = load_config(cfg_path)
    pos = positional(argv)
    cmd = pos[0] if pos else "recommend"
    ARGS = pos[1:]
    try:
        if cmd == "taste-data":
            cmd_taste_data(cfg)
        elif cmd == "recommend":
            cmd_recommend(cfg)
        elif cmd == "weekly":
            cmd_weekly(cfg)
        elif cmd == "watch":
            cmd_watch(cfg, init=("--init" in argv))
        elif cmd == "find":
            cmd_find(cfg)
        elif cmd == "dl":
            cmd_dl(cfg)
        elif cmd == "block":
            cmd_block(cfg)
        else:
            print(__doc__)
    except Exception:
        import traceback
        _tb = traceback.format_exc()
        log(cfg, "FATAL %s\n%s" % (cmd, _tb))
        if not DRY and cmd in ("weekly", "watch"):
            try:
                notify(cfg, "❌ anime-taste %s failed: %s" % (cmd, (_tb.strip().splitlines() or [""])[-1][:200]))
            except Exception:
                pass
        raise


if __name__ == "__main__":
    main()

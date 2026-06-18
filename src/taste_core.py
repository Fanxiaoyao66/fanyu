# -*- coding: utf-8 -*-
"""Shared helpers for anime-taste: config loading, title normalization, and the
profile-driven scoring engine. Pure standard library."""
import json, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_json(obj, path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def _strip_comments(obj):
    """Drop keys starting with '_' (our inline JSON doc fields) recursively."""
    if isinstance(obj, dict):
        return {k: _strip_comments(v) for k, v in obj.items() if not k.startswith("_")}
    if isinstance(obj, list):
        return [_strip_comments(v) for v in obj]
    return obj


def load_config(path=None):
    """Load config.json (falls back to config.example.json). Resolves relative paths
    against the repo root and exposes them under cfg['_paths']."""
    path = path or os.environ.get("ANIME_TASTE_CONFIG")
    if not path:
        for cand in (os.path.join(ROOT, "config.json"), os.path.join(ROOT, "config.example.json")):
            if os.path.exists(cand):
                path = cand
                break
    cfg = _strip_comments(load_json(path))
    base = os.path.dirname(os.path.abspath(path))
    paths = cfg.get("paths", {})
    cfg["_paths"] = {k: (v if os.path.isabs(v) else os.path.join(base, v)) for k, v in paths.items()}
    cfg["_root"] = base
    return cfg


# ---- title normalization (strip season markers / punctuation for fuzzy matching) ----
_SEASON = re.compile(r"第[一二三四五六七八九十百零\d]+[季期部]")
_PUNCT = re.compile(r"[\s　・·、，,。.!！?？/／〜~\-—:：;；\"'’()（）【】\[\]]")


def norm(s):
    s = (s or "").strip().lower()
    s = _SEASON.sub("", s)
    s = re.sub(r"[s](eason)?\s*\d+", "", s)
    s = re.sub(r"(part)\.?\s*\d+", "", s)
    s = re.sub(r"(剧场版|ova|oad|特别篇|总集篇)", "", s)  # 剧场版/特别篇/总集篇
    s = _PUNCT.sub("", s)
    return s.replace("的", "").replace("之", "")  # drop 的 / 之


_SEQUEL = re.compile(r"第[二三四五六七八九十百\d]+[季期]|[Ss]eason\s*\d|[Ss]\d|Part\.?\s*\d|第\d+季")


def is_sequel(name):
    return bool(_SEQUEL.search(name or ""))


# ---- scoring engine ----
def make_scorer(profile):
    """Return score(entry) -> (total, cluster_key, quality_score) using a taste profile dict."""
    profile = _strip_comments(profile)
    clusters = profile.get("clusters", {})
    global_tags = profile.get("global_tags", {})
    negative_tags = profile.get("negative_tags", {})
    genre_weights = profile.get("genre_weights", {})
    quality_gate = sorted(profile.get("quality_gate", []), key=lambda x: -x[0])
    year_penalty = sorted(profile.get("year_penalty", []), key=lambda x: x[0])

    def quality(e):
        s = e.get("al_score")
        if s is None:
            v = e.get("vote")
            s = float(v) * 10 if v else None
        if s is None:
            return -1.0, None
        for threshold, bonus in quality_gate:
            if s >= threshold:
                return bonus, s
        return 0.0, s

    def score(e):
        tags = set(e.get("al_tags") or [])
        gens = set(e.get("al_genres") or []) | set(e.get("genres") or [])
        cluster_scores = {}
        for key, c in clusters.items():
            cluster_scores[key] = sum(w for t, w in (c.get("tags") or {}).items() if t in tags)
        glob = sum(w for t, w in global_tags.items() if t in tags)
        neg = sum(w for t, w in negative_tags.items() if t in tags)
        gen = sum(w for g, w in genre_weights.items() if g in gens)
        q, sc = quality(e)
        total = sum(cluster_scores.values()) + glob + neg + gen + q
        try:
            yr = int(e.get("year") or 0)
            if yr:
                for threshold, pen in year_penalty:
                    if yr < threshold:
                        total += pen
                        break
        except Exception:
            pass
        cl = max(cluster_scores.items(), key=lambda x: x[1])[0] if cluster_scores else "all"
        return total, cl, sc

    return score


def quality_value(e):
    s = e.get("al_score")
    if s is None:
        v = e.get("vote")
        s = float(v) * 10 if v else None
    return s


def watched_names(watched, profile):
    """All titles to exclude from recommendations: watched library + profile.extra_watched."""
    names = []
    for s in (watched.get("series", []) + watched.get("movies", [])):
        if s.get("played") or s.get("pct"):
            names.append(s.get("name"))
    names += _strip_comments(profile).get("extra_watched", [])
    return [n for n in names if n]


def make_excluder(names):
    ex = set(norm(w) for w in names if len(norm(w)) >= 2)

    def excluded(name):
        nm = norm(name)
        return any(nm == w or nm.startswith(w) or (len(w) >= 4 and w in nm) for w in ex)

    return excluded

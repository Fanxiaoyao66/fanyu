"""Read-only v4 metadata overlay. No calls to external services during scoring."""

from pathlib import Path
import json, hashlib

LABEL_WEIGHT = {
    "感情推进": 2.6,
    "互动与暧昧": 1.8,
    "直球恋爱": 2.2,
    "甜度好评": 1.8,
    "同居相处": 1.5,
    "共同生活": 0.7,
    "职场日常": 0.6,
    "温暖治愈": 1.25,
    "作画好评": 1.6,
    "策略智斗": 1.2,
    "奇幻成长": 0.8,
    "经营建设": 0.8,
    "人物塑造好评": 1.5,
    "关系拖沓": -2.4,
    "剧情降智": -4.8,
    "情绪沉重反馈": -2.3,
    "作画不稳": -2.6,
    "收尾争议": -2.3,
    "感情线套路": -1.6,
}


def apply_catalog(db, path):
    with Path(path).open(encoding="utf-8") as f:
        meta = json.load(f)
    assert meta["schema"] == 4
    for e in db:
        key = hashlib.sha256((e["name"] + "\0" + e["quark"]).encode()).hexdigest()
        info = meta["records"].get(key)
        if not info or info.get("hold"):
            # Still visible through exact lookup, never scored as reliable anime metadata.
            e["hold"] = True
            e.update(al_tags=[], al_genres=[], al_score=None, vote=None, tmdb_id=None)
            continue
        e.update(info)
        if "poster" not in info and e.get("tmdb_id") is None:
            e["poster"] = None
    return db


def bonus(e, query):
    d = e.get("ai_tags", {})
    bonus = 0
    for label, signal in d.items():
        if query and ("致郁" in query and label == "情绪沉重反馈"):
            continue
        if label in (
            "感情推进",
            "互动与暧昧",
            "直球恋爱",
            "甜度好评",
            "同居相处",
            "共同生活",
        ) and "Romance" not in e.get("al_genres", []):
            continue
        bonus += LABEL_WEIGHT.get(label, 0) * signal["conf"]
    return min(5.5, max(-7, bonus)) - max(0, 0.62 - e.get("reliability", 1)) * 8


def grade(v):
    return "高" if v >= 0.75 else ("中" if v >= 0.45 else "低")


def tagline(e):
    if not e.get("combined"):
        return ""
    labels = sorted(
        e.get("ai_tags", {}), key=lambda k: -abs(LABEL_WEIGHT.get(k, 0)) * e["ai_tags"][k]["conf"]
    )
    labels = [k for k in labels if k in LABEL_WEIGHT and e["ai_tags"][k]["conf"] >= 0.60]
    detail = "综合 %.1f/100 · 可信度%s" % (e["combined"], grade(e["reliability"]))
    if labels:
        detail += " · " + "、".join(labels[:2])
    return detail


def show(db, query):
    from anime_rank import names

    if not query:
        print("请输入番名或 bgm:编号")
        return

    def rank(e):
        if e["name"] == query or query == e.get("uid"):
            return 4
        parts = [e["name"], e.get("canonical_name") or "", e.get("original_name") or ""]
        if query in parts:
            return 3
        if names(query) & names(e["name"]):
            return 2
        if any(query.casefold() in t.casefold() for t in parts):
            return 1
        return 0

    hits = [(rank(e), e) for e in db]
    hits = sorted((t for t in hits if t[0]), key=lambda t: -t[0])
    if not hits:
        print("未匹配到目录作品")
        return
    seen = set()
    for relevance, e in hits:
        if relevance < hits[0][0] or len(seen) >= 8:
            break
        if e.get("hold"):
            print(e["name"], "作品或版本尚未确认，保留目录记录，暂停自动推荐。")
            continue
        if e["uid"] in seen:
            continue
        seen.add(e["uid"])
        print("《%s》 %s  %s" % (e["name"], e["year"], e["uid"]))
        print(
            "作品匹配把握 %s，%d 个来源参与综合分。"
            % (grade(e["match_confidence"]), e["rating_sources"]),
            tagline(e),
        )
        for field, label, id_field in [
            ("anilist", "AniList", "al_id"),
            ("mal", "MyAnimeList", "mal_id"),
            ("bangumi", "Bangumi", "bangumi_id"),
            ("tmdb", "TMDB", "tmdb_route"),
        ]:
            item = e["ratings"].get(field)
            if not item or not item.get("score") or not item.get("n"):
                print(label, e.get(id_field) or "无匹配", "暂无可用评分")
                continue
            print(
                "%s %s · %g/%s · %s 人 · %s%s"
                % (
                    label,
                    e.get(id_field),
                    item["score"],
                    item["scale"],
                    format(item["n"], ","),
                    item["date"],
                    " · 全剧参考，未计入分季综合分"
                    if item["scope"] == "series"
                    else (" · 分篇参考，未计入综合分" if item["scope"] == "segment" else ""),
                )
            )
        if e.get("content", {}).get("flags"):
            print("内容依据　" + "、".join(e["content"]["flags"]))
        read = e.get("ai_inputs", {})
        print(
            "本地语义分析使用 %d 份简介、%d 份角色资料、%d 条短评。"
            % (read.get("s", 0), read.get("c", 0), read.get("r", 0))
        )
        for label, s in e.get("ai_tags", {}).items():
            print(
                label,
                grade(s["conf"]),
                "、".join(
                    "%s %d"
                    % (
                        {
                            "s": "简介",
                            "c": "角色",
                            "r": "短评",
                            "a": "AniList",
                            "m": "MAL",
                            "b": "Bangumi",
                        }[k],
                        v,
                    )
                    for k, v in s["evidence"].items()
                ),
            )
        if not e.get("ai_tags"):
            print("缺少足够证据，暂不添加个人偏好标签。")

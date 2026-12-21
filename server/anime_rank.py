"""Local, deterministic content recommender. No network, downloads or state writes."""

import collections as co
import datetime as dt
import math
import re
import unicodedata
import anime_meta

# Names are used only as whole keys. Never exclude a title just because e.g. it contains "日常".
SEASON = re.compile(
    r"第[一二三四五六七八九十百零两\d]+[季期部]|(?:season|s|part)\.?\s*\d+(?!\d)|\b\d+(?:nd|rd|th)\s*season",
    re.I,
)
SIDE = re.compile(
    r"剧场版|劇場版|特别篇|特別篇|特典|总集篇|外传|外傳|番外篇|电影|续篇|续作|后篇|完结篇|最终季|新婚旅行篇|新作篇|第[二三四五六七八九十\d]+章|[二三四五六七八九十]期|(?:^|[\s：:])(?:ova|oad|ona|special|ii|iii|iv|final|2nd|3rd|4th)\b|[ⅡⅢⅣ]|(?:篇|篇章)$",
    re.I,
)
# The catalog has no franchise relation field. These sequel subtitles contain no season number.
FOLLOWUP = re.compile(
    r"百年任务|千年血战|死神千年|物语系列|新\s*吊带袜天使|JOJO.*飙马野郎|辉夜大小姐.*通往大人|龙珠超|龙珠大魔|龙珠改|来自深渊.*烈日|传颂之物.*二人的白皇|刃牙道|焰烬曙明|Ave Mujica|MIRAI DAYS|刀剑神域.*GGO|Fate/Grand Order|魔法科高校的劣等生.*追忆|鬼灭之刃.*(?:游郭|刀匠|柱训练)|续章|接续篇|续集|终章|最终章|后半|后半部|后半段|续编|特別编",
    re.I,
)
ALIASES = [
    ("青春猪头少年不会梦到兔女郎学姐", "青春猪头少年不会梦到圣诞服女郎", "青春猪头少年"),
    ("堀与宫村", "堀与宫村 piece", "堀与宫村 -piece-", "堀与宫村 缺失的碎片"),
    ("和班上第二可爱的女孩子成为了朋友", "和班上第二可爱的女孩成为朋友", "班上第二可爱"),
    ("和山田进行LV.999的恋爱", "和山田谈场Lv999的恋爱"),
    ("夫妇以上，恋人未满。", "夫妻之上", "夫妇以上恋人未满"),
    ("蓝箱", "青之箱", "青春之箱"),
    ("漾出", "Overflow"),
    ("相反的你和我", "正相反的你与我"),
    ("春物", "我的青春恋爱物语果然有问题"),
    ("无职转生", "无职转生～到了异世界就拿出真本事～"),
    ("邻家的天使同学", "关于邻家的天使大人不知不觉把我惯成了废人这档子事"),
    ("欢迎来到日本，精灵小姐。", "欢迎来到日本，妖精小姐。"),
    ("恶魔高校", "恶魔高校D×D"),
    ("OVERLORD", "OVERLORD 不死者之王", "不死者之王"),
    ("影之实力者", "想要成为影之实力者！"),
    ("史莱姆", "关于我转生变成史莱姆这档事"),
    ("魔王学院的不适任者", "魔王学院的不适合者"),
]


def key(name):
    s = unicodedata.normalize("NFKC", str(name or "")).casefold()
    s = re.sub(r"[\(（]\d{4}[\)）]$", "", s.strip())
    return re.sub(r"[\W_的之]+", "", SEASON.sub("", s))


CANON = {key(v): key(group[0]) for group in ALIASES for v in group}


def names(s):
    s = s or ""
    parts = [s] + [p for p in re.split(r"[/／|]", s) if len(key(p)) >= 2]
    return {CANON.get(k, k) for p in parts if (k := key(p))}


def identities(row):
    out = names(row["name"]) | names(row.get("original_name"))
    if row.get("uid"):
        out.add(row["uid"])
    if row.get("tmdb_id") and row.get("media_type") != "movie":
        out.add("tv:" + str(row["tmdb_id"]))
    if row.get("quark"):
        out.add("q:" + row["quark"].split("?")[0].split("#")[0].rstrip("/"))
    return out


def groups(rows):
    # Connect alternate releases, translated names and common series IDs transitively.
    idx = {}
    for r in rows:
        ks = identities(r)
        for k in tuple(ks):
            ks.update(idx.get(k, ()))
        for k in ks:
            idx[k] = ks
    return idx


def family(idx, ks):
    return set().union(*(idx.get(k, {k}) for k in ks))


def season(e):
    name = e["name"]
    return bool(
        SEASON.search(name)
        or SIDE.search(name)
        or FOLLOWUP.search(name)
        or re.search(r"(?<![0-9])[2-9]$|(?:[2-9]|二|三|四)期$", name.strip())
    )


def tags(e):
    return set(e.get("al_genres") or ()) | set(e.get("al_tags") or ()) | set(e.get("ai_tags", {}))


def num(value, default=0):
    try:
        return float(value) if math.isfinite(float(value)) else default
    except (ValueError, TypeError):
        return default


def rating(e):
    if "combined" in e or e.get("hold"):
        return num(e.get("combined"))
    a = num(e.get("al_score"))
    v = num(e.get("vote")) * 10
    n = max(0, num(e.get("vote_count")))
    # A handful of TMDB votes cannot outrank a well-established title on their own.
    if a:
        w = 0.18 * n / (n + 80) if v else 0
        return a * (1 - w) + v * w
    if v and n >= 12:
        return (n * v + 40 * 66) / (n + 40)
    return 0


# Low weight for ubiquitous descriptors. Salient motifs have priority over cast demographics.
SIGNALS = {
    "Romance": 2.25,
    "Slice of Life": 1.34,
    "Fantasy": 1.65,
    "Isekai": 2.1,
    "Adventure": 1.23,
    "Action": 1.12,
    "Comedy": 0.76,
    "Drama": 0.78,
    "School": 1.24,
    "Supernatural": 1.16,
    "Iyashikei": 1.54,
    "Cohabitation": 1.63,
    "Love Triangle": 1.28,
    "Fake Relationship": 1.56,
    "Marriage": 1.48,
    "Coming of Age": 1.18,
    "Office": 1.38,
    "Work": 1.21,
    "College": 1.42,
    "Gyaru": 1.36,
    "Magic": 1.38,
    "Swordplay": 1.26,
    "Dungeon": 1.54,
    "Super Power": 1.23,
    "Reincarnation": 1.38,
    "Kingdom Management": 1.72,
    "Found Family": 1.24,
    "Level System": 1.55,
    "Overpowered Main Characters": 1.55,
    "Video Games": 1.46,
    "Urban Fantasy": 1.18,
    "Male Protagonist": 0.42,
    "Female Protagonist": 0.25,
    "Heterosexual": 0.57,
    "Primarily Teen Cast": 0.24,
    "Primarily Adult Cast": 0.65,
    "Primarily Male Cast": 0.25,
    "Primarily Female Cast": 0.25,
    "Ensemble Cast": 0.36,
    "Shounen": 0.31,
    "Seinen": 0.4,
    "Shoujo": 0.5,
    "Nudity": 0.14,
    "CGI": 0.14,
    "LGBTQ+ Themes": 0.15,
    "Ecchi": 0.37,
    "Female Harem": 0.61,
    "Harem": 0.47,
    "Hentai": 0.7,
    "Slapstick": 0.58,
}
LABELS = {
    "Cohabitation": "同居日常",
    "Fake Relationship": "假扮情侣",
    "Marriage": "婚姻题材",
    "Office": "办公室日常",
    "Work": "职场生活",
    "College": "大学生活",
    "Gyaru": "辣妹角色",
    "Otaku Culture": "宅文化",
    "Love Triangle": "三角关系",
    "Childhood Friend": "青梅竹马",
    "Coming of Age": "青春成长",
    "Kuudere": "外冷内热",
    "Tsundere": "傲娇互动",
    "School Club": "社团活动",
    "School": "校园生活",
    "Iyashikei": "治愈日常",
    "Kingdom Management": "领地经营",
    "Level System": "升级成长",
    "Overpowered Main Characters": "强势主角",
    "Dungeon": "地下城探索",
    "Reincarnation": "转生",
    "Found Family": "伙伴羁绊",
    "Swordplay": "剑术对决",
    "Video Games": "游戏世界",
    "Magic": "魔法",
    "Super Power": "超能力",
    "Supernatural": "超自然事件",
    "Urban Fantasy": "都市奇幻",
    "Isekai": "异世界",
    "Time Loop": "时间循环",
    "Adventure": "冒险",
    "Fantasy": "奇幻",
    "Romance": "恋爱",
    "Slice of Life": "生活日常",
    "Mystery": "解谜",
    "Comedy": "喜剧",
    "Action": "动作",
    "Sci-Fi": "科幻",
    "Sports": "运动",
    "Music": "音乐",
    "Drama": "剧情",
    "Mecha": "机甲",
    "Food": "美食",
    "Historical": "历史",
    "Villainess": "反派千金",
    "Parody": "恶搞",
    "Psychological": "心理博弈",
    "Economics": "经济经营",
    "Travel": "旅途见闻",
    "Family Life": "家庭生活",
    "Cooking": "料理",
    "Time Manipulation": "时间能力",
}


def themes(t):
    result = set()
    if "Romance" in t:
        result.add("恋爱")
    if "Isekai" in t or (
        "Fantasy" in t
        and t
        & {
            "Magic",
            "Adventure",
            "Swordplay",
            "Reincarnation",
            "Action",
            "Dungeon",
            "Kingdom Management",
        }
    ):
        result.add("奇幻冒险")
    if "Slice of Life" in t or "Iyashikei" in t:
        result.add("日常")
    if "Action" in t:
        result.add("战斗")
    for tag in ("Mystery", "Music", "Sports", "Mecha", "Sci-Fi", "Video Games", "Psychological"):
        if tag in t:
            result.add(LABELS[tag])
    return result


def lane(t):
    if "Romance" in t:
        if "Isekai" in t or "Fantasy" in t:
            return "奇幻恋爱"
        if "Historical" in t:
            return "年代恋爱"
        if t & {"Office", "Work"}:
            return "职场恋爱"
        if "College" in t:
            return "大学恋爱"
        if "School" in t:
            return "校园恋爱"
        return "恋爱"
    if "Isekai" in t:
        return "异世界"
    if "Fantasy" in t:
        return "奇幻"
    for k in ("Mystery", "Sci-Fi", "Sports", "Action", "Slice of Life", "Comedy", "Music"):
        if k in t:
            return LABELS[k]
    return "剧情"


def vector(e, idf):
    t = tags(e)
    g = set(e.get("al_genres") or ())
    pos = {k: i for i, k in enumerate(e.get("al_tags") or ())}
    v = {
        k: SIGNALS.get(k, 1.12 if k in g else 0.77)
        * idf.get(k, 1)
        * (1 if k in g else 1 / math.sqrt(1 + pos.get(k, 0) * 0.064))
        for k in sorted(t)
    }
    for a, b, f in [
        ("Romance", "School", 1.38),
        ("Romance", "Slice of Life", 1.32),
        ("Romance", "Fantasy", 1.1),
        ("Romance", "Work", 1.25),
        ("Romance", "Supernatural", 1.17),
        ("Romance", "Comedy", 1),
        ("Fantasy", "Adventure", 1.25),
        ("Fantasy", "Magic", 1.15),
        ("Fantasy", "Action", 1.1),
        ("Isekai", "Magic", 1.28),
        ("Isekai", "Slice of Life", 1.22),
        ("Isekai", "Reincarnation", 1.05),
    ]:
        if {a, b} <= t:
            v[a + "+" + b] = f
    for label, evidence in e.get("ai_tags", {}).items():
        if anime_meta.LABEL_WEIGHT.get(label, 0) < 0 or evidence.get("group") == "观众提醒":
            v.pop(label, None)
        else:
            v[label] = (
                0.95 if label in anime_meta.LABEL_WEIGHT else 0.62 if evidence.get("semantic") else 0.42
            ) * evidence["conf"]
    length = math.sqrt(sum(x * x for x in v.values())) or 1
    return {k: x / length for k, x in v.items()}


def sim(a, b):
    if len(a) > len(b):
        a, b = b, a
    return sum(v * b.get(k, 0) for k, v in a.items())


def strength(s):
    """Series-level, bounded. A play click, an unstarted show or mere ownership contribute zero."""
    total = s["total"]
    done = s["played"]
    deep = s["deep"]
    if s.get("favorite"):
        return 1.22
    if done < 3 and deep < 3:
        return 0
    progress = min(1, done / max(1, total))
    weight = 0.12 + 0.32 * min(done / 10, 1) + 0.21 * progress
    if done == total and total >= 5:
        weight += 0.09
    # Cap both length and recency. One 90-episode franchise cannot dominate.
    if deep >= 2:
        recency = 2 ** (-max(s["age"], 0) / 45)
        weight += min(deep / 7, 1) * (0.16 + 0.23 * recency)
        weight += min(1, s["burst"] / 6) * 0.11
    return min(1.12, weight)


def query_groups(query, syns):
    if not query:
        return []
    words = query.casefold()
    hits = []
    for word in sorted(syns, key=len, reverse=True):
        if word in words:
            group = set(syns[word])
            if group not in hits:
                hits.append(group)
            words = words.replace(word, " ")
    return hits or [{query.strip()}]


def applies(r, groups):
    t = {k.casefold() for k in r["_tags"]} | {k.casefold() for k in r.get("genres") or ()}
    mark = r.get("content") or {}
    if mark.get("level") == 3:
        t.add("@hentai")
    elif mark.get("level") == 2:
        t.add("@mature")
    if mark.get("welfare", 0) == 1:
        t.add("@maybe")
    if mark.get("welfare", 0) >= 1:
        t.add("@broad")
    if mark.get("welfare", 0) >= 2:
        t.add("@ecchi")
    if mark.get("welfare", 0) >= 3:
        t.add("@strong")
    return all(any(k.casefold() in t for k in options) for options in groups)


class Ranker:
    def __init__(self, db, series, profile, state, extra, folders, today):
        self.today = today
        self.series = series
        self.idx = groups(db)
        self.rows = []
        self.lookup = co.defaultdict(list)
        self.state = state
        self.owned = set()
        self.blocked = set()
        self.positive = {}
        self.negative = {}
        self.exposed = {}
        self.matched = {}
        self.by_name = {}
        self.library_titles = {}
        self.suppressed = set()
        counts = co.Counter(k for e in db for k in tags(e))
        idf = {k: 0.81 + 0.15 * min(3.4, math.log((len(db) + 1) / (n + 1))) for k, n in counts.items()}
        for e in db:
            r = dict(e)
            r["_keys"] = family(self.idx, identities(e))
            r["_tags"] = tags(e)
            r["_vec"] = vector(e, idf)
            r["_lane"] = lane(r["_tags"])
            r["_themes"] = themes(r["_tags"])
            r["_quality"] = rating(e)
            self.rows.append(r)
            for k in identities(e):
                self.lookup[k].append(r)
        for n in list(folders) + list(extra):
            self.owned.update(self.keys(n))
        prefs = profile.get("explicit_preferences") or {}
        anchors = prefs.get("visual_anchors") or []
        self.anchors = set().union(*(self.keys(n) for n in anchors))
        for s in series:
            ks = self.keys(s["name"]) | self.keys(s.get("original")) | self.keys(s.get("folder"))
            if s.get("tmdb"):
                ks |= family(self.idx, {"tv:" + str(s["tmdb"])})
            self.owned.update(ks)
            r = self.resolve(s["name"], s.get("tmdb"), s.get("original"), s.get("folder"))
            self.by_name[s["name"]] = s
            if r:
                for k in names(s["name"]) | names(s.get("folder")):
                    self.library_titles[k] = r
                self.matched[s["id"]] = r
                self.seed(r, s["name"], strength(s))
        for n in anchors:
            r = self.resolve(n)
            if r:
                self.seed(r, n, 1.32)
            self.owned.update(self.keys(n))
        # Explicit feedback overrides inferences and remains separate from one-title blocks.
        for n in state.get("blocked", []):
            self.blocked.update(self.keys(n))
        for n, signal in state.get("feedback", {}).items():
            ks = self.keys(n)
            r = self.resolve(n)
            if signal in ("seen", "like", "dislike"):
                self.owned.update(ks)
            if r and signal == "like":
                self.seed(r, n, 1.55)
            if signal in ("dislike", "seen", "like"):
                self.suppressed.update(ks)
            if r and signal == "dislike":
                self.negative[r["name"]] = r
                self.positive.pop(r["name"], None)
        for n, d in state.get("pushed", {}).items():
            try:
                age = (today - dt.date.fromisoformat(d)).days
            except (ValueError, TypeError):
                age = 0
            for k in self.keys(n):
                self.exposed[k] = min(age, self.exposed.get(k, 99999))

    def keys(self, n):
        ks = names(n)
        out = family(self.idx, ks)
        for k in ks:
            if k in self.library_titles:
                out.update(self.library_titles[k]["_keys"])
        return out

    def resolve(self, n, tid=None, original=None, folder=None):
        if not tid:
            for k in sorted(names(n)):
                if k in self.library_titles:
                    return self.library_titles[k]
        hits = []
        for k in (["tv:" + str(tid)] if tid else []) + sorted(
            names(n) | names(original) | names(folder)
        ):
            hits.extend(self.lookup.get(k, ()))
        if not hits:
            return None
        return max(
            hits,
            key=lambda r: (
                bool(tid and str(r.get("tmdb_id")) == str(tid)),
                bool(r["_vec"]),
                key(r["name"]) == key(n),
                r.get("media_type") != "movie",
                not season(r),
                len(r.get("al_tags") or []),
            ),
        )

    def seed(self, r, n, w):
        if not w or not r["_vec"]:
            return
        if self.positive.get(r["name"], (0,))[0] < w:
            self.positive[r["name"]] = (w, n, r)

    def rank(self, n=6, query="", syns=None, ref=None, local=False):
        groups = query_groups(query, syns or {})
        targeted = bool(query or ref)
        if ref and not ref["_vec"]:
            return []
        pool = []
        if local:
            for s in self.series:
                r = self.matched.get(s["id"])
                if r and s["total"] and not (s["played"] or s["started"]):
                    pool.append(dict(r, name=s["name"], _local=True, _episodes=s["total"]))
        else:
            pool = self.rows
        eligible = []
        for r in pool:
            keys = r["_keys"]
            if r.get("hold") or (not local and (r.get("sequel") or r.get("upcoming"))):
                continue
            if keys & (self.blocked | self.suppressed) or not r["_vec"]:
                continue
            if ref and keys & ref["_keys"]:
                continue
            if groups and not applies(r, groups):
                continue
            if not local:
                if keys & self.owned or season(r) or r.get("media_type") == "movie":
                    continue
                if not re.fullmatch(
                    r"https://pan\.quark\.cn/s/[\w-]+(?:[?#/][^\s]*)?", r.get("quark") or ""
                ):
                    continue
                if r.get("quark_link_status") not in (None, "accessible", "ok"):
                    continue
                if r.get("original_language") not in ("ja", None, "zh"):
                    continue
                if r.get("genres") and "动画" not in r["genres"]:
                    continue
            t = r["_tags"]
            year = num(r.get("year"))
            if year > self.today.year:
                continue
            if not query and ("Anthology" in t or len(r.get("al_genres") or ()) > 6):
                continue
            if not query and (len(r.get("al_tags") or ()) < 4 and r["_quality"] < 78):
                continue
            if any(x in query for x in ["甜", "纯爱", "治愈"]) and t & {
                "Horror",
                "Tragedy",
                "Gore",
                "Suicide",
                "Death Game",
            }:
                continue
            if any(x in query for x in ["甜", "纯爱"]) and not t & {
                "Comedy",
                "Slice of Life",
                "Iyashikei",
            }:
                continue
            age = min((self.exposed[k] for k in keys if k in self.exposed), default=99999)
            if not local and age < (30 if query else 120):
                continue
            quality = r["_quality"]
            if not local and quality < (60 if query else 67):
                continue
            if ref:
                common = ref["_themes"] & r["_themes"]
                if not common:
                    continue
                if "Romance" in ref["_tags"] and "Romance" not in t:
                    continue
                if "Isekai" in ref["_tags"] and "Isekai" not in t:
                    continue
                if (
                    "Romance" not in ref["_tags"]
                    and "奇幻冒险" in ref["_themes"]
                    and "奇幻冒险" not in common
                ):
                    continue
                affinity = sim(ref["_vec"], r["_vec"])
                if affinity < 0.29:
                    continue
                focus = ref["_tags"]
                if {"Romance", "Supernatural", "Mystery"} <= focus and not (
                    t & {"Supernatural", "Mystery"}
                ):
                    continue
                if (
                    "Romance" in focus
                    and "Action" not in focus
                    and "Action" in t
                    and t & {"Gangs", "Crime", "Gore"}
                ):
                    continue
                if (
                    "Romance" in focus
                    and "Work" in focus
                    and "Office" in focus
                    and not t & {"Office", "Work", "Workplace"}
                ):
                    continue
                if len(
                    t
                    & ref["_tags"]
                    - {
                        "Romance",
                        "Comedy",
                        "Drama",
                        "Action",
                        "Male Protagonist",
                        "Female Protagonist",
                        "Heterosexual",
                        "Primarily Teen Cast",
                    }
                ) < 2 and not (
                    t
                    & ref["_tags"]
                    & {
                        "Isekai",
                        "Supernatural",
                        "Work",
                        "Magic",
                        "School",
                        "Dungeon",
                        "Cohabitation",
                        "Fake Relationship",
                    }
                ):
                    continue
            else:
                affinity = 0
            # Compare against a few close neighbors, not a single all-purpose average.
            matches = sorted(
                (
                    (sim(r["_vec"], a["_vec"]) * w, title, a)
                    for w, title, a in self.positive.values()
                    if a["_themes"] & r["_themes"] and not keys & a["_keys"]
                ),
                key=lambda x: (-x[0], x[1]),
            )
            best = matches[0][0] if matches else 0
            neighbors = 0.56 * best + 0.44 * sum(m[0] for m in matches[:5]) / 5
            if not targeted and self.positive and best < 0.255:
                continue
            avoid = max((sim(r["_vec"], a["_vec"]) for a in self.negative.values()), default=0)
            base = neighbors * (18 if ref else 51) + affinity * 60
            base += 0.54 * max(-10, min(15, (quality or 66) - 70))
            base -= min(10, max(0, 2018 - year) * 0.78) if year else 2.6
            base += min(2, max(0, year - 2019) * 0.32)
            base -= max(0, avoid - 0.27) * 38
            if age < 99999 and not local:
                base -= max(3, 14 - age / 32)
            if not local and r.get("quark_link_status") == "accessible":
                base += 1.1
            base -= (
                min(
                    12,
                    5 * len(t & {"Gore", "Tragedy", "Suicide", "Horror", "Death Game", "Body Horror"}),
                )
                if "致郁" not in query
                else 0
            )
            if "Romance" in t and t & {
                "Cohabitation",
                "Marriage",
                "Fake Relationship",
                "College",
                "Work",
                "Iyashikei",
            }:
                base += 2
            if t & {"Boys' Love", "Male Harem"} and not (
                "耽美" in query or "逆后宫" in query or "bl" in query.lower()
            ):
                base -= 21
            if "Yuri" in t and "Heterosexual" not in t and "百合" not in query:
                base -= 3
            if "Male Protagonist" in t and "Heterosexual" in t:
                base += 1.1
            if "Primarily Child Cast" in t:
                base -= 5
            if r.get("original_language") == "zh":
                base -= 6
            if len(r.get("al_tags") or ()) < 5:
                base -= 4
            if not targeted and "奇幻冒险" in r["_themes"] and "Romance" not in t:
                base += 3 * min(
                    1, sum(w for w, _, a in self.positive.values() if "奇幻冒险" in a["_themes"]) / 10
                )
            base += anime_meta.bonus(r, query)
            if not targeted and self.positive and base < 13:
                continue
            source = ref or (matches[0][2] if matches else None)
            anchor = ref.get("_reference", ref["name"]) if ref else (matches[0][1] if matches else "")
            if not ref and best < 0.18:
                anchor, source = "", None
            eligible.append(
                dict(r, _score=base, _near=affinity or best, _anchor=anchor, _reason=reason(r, source))
            )
        # Maximal marginal relevance. Discourage a full slate of near copies; no forced genre slots.
        selected = []
        used = set()
        lanes = co.Counter()
        refs = co.Counter()
        # Encourage exploration of other well-supported interests without fixed genre quotas.
        represented = co.Counter()

        def area(r):
            if "Romance" in r["_tags"]:
                return "感情"
            if "奇幻冒险" in r["_themes"]:
                return "冒险"
            return "其他"

        for r in eligible:
            r["_overlap"] = 0
        while eligible and len(selected) < n:

            def utility(r):
                return (
                    r["_score"]
                    - (6 if targeted else 12) * r["_overlap"]
                    - (0 if targeted else 2.6) * represented[area(r)]
                    - (1.15 if targeted else 4) * lanes[r["_lane"]]
                    - (0 if ref else 2.2) * refs[r["_anchor"]]
                )

            win = max(eligible, key=lambda r: (utility(r), r["_quality"], r["name"]))
            selected.append(win)
            represented[area(win)] += 1
            used |= win["_keys"]
            refs[win["_anchor"]] += 1
            lanes[win["_lane"]] += 1
            eligible = [e for e in eligible if not used & e["_keys"]]
            for e in eligible:
                e["_overlap"] = max(e["_overlap"], sim(e["_vec"], win["_vec"]))
        return selected


def reason(r, source):
    shared = r["_tags"] & source["_tags"] if source else set()
    combos = [
        (("Work", "Romance"), "从工作场景展开的感情线"),
        (("Cohabitation", "Romance"), "住在同一屋檐下的感情变化"),
        (("Fake Relationship", "Romance"), "假扮情侣的设定"),
        (("College", "Romance"), "大学里的恋爱故事"),
        (("Otaku Culture", "School", "Romance"), "校园恋爱和宅文化"),
        (("School", "Romance", "Slice of Life"), "校园恋爱里的相处细节"),
        (("School", "Romance"), "校园里的感情线"),
        (("Supernatural", "Romance"), "超自然事件与恋爱交织的故事"),
        (("Romance", "Fantasy"), "奇幻背景下的感情线"),
        (("Romance", "Slice of Life"), "两个人在日常中相处的细节"),
        (("Fantasy", "Found Family"), "奇幻世界里的伙伴羁绊"),
        (("Isekai", "Magic"), "异世界里的魔法冒险"),
        (("Isekai", "Reincarnation"), "转生到异世界的设定"),
        (("Dungeon", "Adventure"), "地下城里的探索冒险"),
        (("Swordplay", "Action"), "以剑术为看点的战斗"),
        (("Adventure", "Fantasy"), "奇幻世界里的旅途"),
        (("Slice of Life", "Iyashikei"), "轻松治愈的日常"),
    ]
    for features, label in combos:
        if shared.issuperset(features):
            return label
    common = [v for k, v in LABELS.items() if k in shared][:2]
    unique = [v for k, v in LABELS.items() if k in r["_tags"] - shared][:1]
    if not common:
        return "、".join([v for k, v in LABELS.items() if k in r["_tags"]][:3]) or r["_lane"]
    return "、".join(common) + ("。这部还加入了" + unique[0] if unique else "")

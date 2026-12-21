"""Private hybrid classifier. Keep direct text evidence distinct from cross-platform corroboration."""

from sources import *
import vectors34 as V, tag_sources, content34, traits34 as H, hashlib
from vectors34 import np
from collections import Counter, defaultdict

MODEL = "bge-small-zh-v1.5-int8.sem34"
RULES = [
    (n, a, re.compile(p, re.I), re.compile(neg, re.I) if neg else None, src, sites)
    for n, a, p, neg, src, sites in H.T
]
SPECIFIC = [
    "三维动画",
    "中世纪风格",
    "中二病",
    "乐队演奏",
    "乡村慢生活",
    "人工智能",
    "偶像舞台",
    "傲娇性格",
    "刑警办案",
    "刺客杀手",
    "剑术对决",
    "单元故事",
    "双向暗恋",
    "反乌托邦",
    "反向穿越",
    "反英雄",
    "变身战斗",
    "古典音乐",
    "同居相处",
    "后宫关系",
    "吸血鬼",
    "哲学思辨",
    "地下城探索",
    "复仇动机",
    "外星来客",
    "多角恋",
    "大学生活",
    "太空探索",
    "女性阵容为主",
    "妖怪传说",
    "妖精与精灵",
    "宅文化",
    "宿敌对决",
    "平行世界",
    "异世界穿越",
    "恶役千金",
    "成年角色为主",
    "户外露营",
    "摇滚音乐",
    "料理美食",
    "末日废土",
    "机器人",
    "机甲驾驶",
    "枪战动作",
    "案件推理",
    "武术格斗",
    "混合媒介",
    "演艺行业",
    "潜伏谍战",
    "球类运动",
    "生死游戏",
    "男性阵容为主",
    "短篇合集",
    "社团活动",
    "神话改编",
    "第一人称视角",
    "经营建设",
    "群像叙事",
    "育儿日常",
    "萌系日常",
    "虚拟网游",
    "被逐出队伍",
    "赛博朋克",
    "超能力者",
    "身体互换",
    "转生重来",
    "轮回重置",
    "逆后宫关系",
    "都市异能",
    "青春成长",
    "青梅竹马",
    "非线性叙事",
    "非血缘家人",
    "魔法少女",
    "魔法设定",
    "魔王与勇者",
    "黑帮犯罪",
    "龙族传说",
]
NEG = re.compile(
    "(?:不是|没有|并非|不算|不怎么|不像|算不上|谈不上|不太|难称|没什么|缺少|未见|缺乏|不够|不靠|毫无|哪里有|想看|本以为|本来以为|原以为|不属于|要是|期待|如果|根本没|称不上|不|无|未).{0,3}$"
)
OTHER = re.compile(
    "(?:原作|原著|漫画里|漫画的|漫画版|小说里|前作|上一季|前几季|第一季的|隔壁|比起|不如|以为|上一部).{0,9}$"
)
SPLIT = re.compile("[，,。！!？?；;\\n]")


def accept(txt, pos, neg, src):
    for m in pos.finditer(txt):
        left = SPLIT.split(txt[: m.start()])[-1]
        right = SPLIT.split(txt[m.end() :])[0]
        if NEG.search(left) or (src == "r" and OTHER.search(left)):
            continue
        if neg and neg.search(left + m.group() + right):
            continue
        return True
    return False


def classify(q, w, texts, cache, anchors):
    rows = list(V.sections(texts))
    found = defaultdict(dict)
    if rows:
        mat = np.stack([cache[V.key(s)] for src, i, s in rows]).astype("f") @ anchors
        thr = np.maximum(0.447, np.maximum(mat.mean(axis=1) + 0.021, mat.max(axis=1) - 0.141))
        ridx, tidx = np.nonzero(mat >= thr[:, None])
        for j, t in zip(ridx.tolist(), tidx.tolist()):
            src, i, txt = rows[j]
            n, a, pos, neg, eligible, _ = RULES[t]
            if src not in eligible or not pos.search(txt) or not accept(txt, pos, neg, src):
                continue
            ref = found[n]
            if i not in ref or mat[j, t] > ref[i][1]:
                ref[i] = (src, float(mat[j, t]))
    ag = set(w["ag"])
    mg = set(w["mg"])
    bg = w["bg"]
    ar = w["ranks"]
    g = ag | mg
    rom = "Romance" in g or bg.get("恋爱", 0) >= 10 or "恋爱主线" in found
    fan = bool(g & {"Isekai", "Fantasy", "Reincarnation"} or "异世界穿越" in found)
    results = {}
    for idx, (name, _, p, neg, eligible, (al, mal, bb)) in enumerate(RULES):
        hits = dict(found.get(name, {}))
        counts = Counter(src for src, v in hits.values())
        n = len(hits)
        peak = max((v for src, v in hits.values()), default=0)
        rank = max((100 if t in ag else ar.get(t, 0) for t in al), default=0)
        votes = max((bg.get(t, 0) for t in bb), default=0)
        sites = {
            x: 1
            for x, y in [("a", rank >= 70), ("m", bool(mg.intersection(mal))), ("b", votes >= 10)]
            if y
        }
        signals = len(sites)
        if not n and not signals:
            continue
        if signals and not n and rows and eligible != "r":
            # A high relative semantic match can support an existing platform facet.
            for j in np.argsort(-mat[:, idx])[:2]:
                src, i, txt = rows[j]
                if (
                    src not in eligible
                    or src == "r"
                    or mat[j, idx] < max(0.585, thr[j] + 0.056, mat[j].max() - 0.038)
                ):
                    continue
                if NEG.search(txt) or re.search("并非|其实不是|并没有|并不像|毫无|不是|从来没", txt):
                    continue
                hits[i] = (src, float(mat[j, idx]))
            counts = Counter(src for src, v in hits.values())
            n = len(hits)
            peak = max((v for src, v in hits.values()), default=0)
        if eligible == "r" and n < 2:
            continue
        if (
            H.G[name] == "恋爱进展"
            and name not in ("久别重逢", "婚姻生活")
            or name in ("关系拖沓", "感情线套路")
        ):
            if not rom and not signals and n < 3:
                continue
        if name == "奇幻成长" and not fan:
            continue
        if name == "伙伴冒险" and "Adventure" not in g and not fan:
            continue
        if name == "校园青春" and not signals and (fan or not counts["s"]):
            continue
        if name == "恋爱主线" and not signals:
            continue
        if name == "恋爱喜剧" and ("Comedy" not in g or not rom) and votes < 10:
            continue
        if name == "心理悬疑" and not (g & {"Mystery", "Suspense", "Thriller", "Horror"}):
            continue
        if name == "超能力者" and not signals and not counts["s"]:
            continue
        if name == "医疗题材" and not signals and n < 2:
            continue
        if (
            name in ("战争与军事", "神话改编", "历史时代", "旅行见闻", "同居相处", "心理悬疑")
            and not signals
            and n == 1
            and not counts["s"]
        ):
            continue
        if name == "刺客杀手" and not signals and "Action" not in g:
            continue
        if name == "创作日常" and not signals and "Action" in g:
            continue
        if name == "同居相处" and not signals and n == 1 and fan:
            continue
        if name == "后宫关系" and "Reverse Harem" in mg:
            continue
        if name == "婚姻生活" and not n and not votes:
            continue
        if name == "乡村慢生活" and not n and not votes:
            continue
        if name == "体育竞赛" and "Sports" not in g and n < 2:
            continue
        if name == "青涩友情" and n < 2 and not counts["s"]:
            continue
        if name == "机甲驾驶" and not signals and not counts["s"]:
            continue
        if name == "时间穿越" and "Time Travel" not in mg and not votes and not n:
            continue
        if (
            name in ("打戏好评", "热血燃系")
            and not g & {"Action", "Adventure", "Sports", "Fantasy", "Mecha"}
            and not signals
            and n < 3
        ):
            continue
        if name == "感情推进" and not (counts["s"] or counts["c"]) and n < 3:
            continue
        if name == "策略智斗" and n == 1 and not signals and not counts["s"]:
            continue
        # Broad platform-only themes need corroboration. Allow specific high-ranking tags with attribution.
        if not n:
            if signals < 2 and not (
                (name in SPECIFIC and rank >= 85 and any(t in ar for t in al))
                or name == "多角恋"
                and "Love Polygon" in mg
                or name == "轮回重置"
                and rank >= 78
            ):
                continue
        elif not signals:
            if not counts["s"] and not counts["c"] and n < 2:
                continue
            if not counts["s"] and n == 1 and peak < 0.515:
                continue
            if n == 1 and peak < 0.486:
                continue
            if (
                n == 1
                and name
                in (
                    "战争与军事",
                    "创作日常",
                    "神话改编",
                    "初恋体验",
                    "幕后阴谋",
                    "身体互换",
                    "历史时代",
                    "刺客杀手",
                    "复仇动机",
                    "枪战动作",
                    "龙族传说",
                    "乡村慢生活",
                    "旅行见闻",
                    "家人亲情",
                    "重组家庭",
                    "都市异能",
                    "中世纪风格",
                    "育儿日常",
                    "魔王与勇者",
                    "刑警办案",
                    "演艺行业",
                    "乐队演奏",
                    "古典音乐",
                    "社团活动",
                    "店铺经营",
                    "球类运动",
                )
                and (not counts["s"] or peak < 0.54)
            ):
                continue
            if (
                n == 1
                and name
                in (
                    "失忆寻踪",
                    "外星来客",
                    "女性主角",
                    "成年角色为主",
                    "婚姻生活",
                    "非血缘家人",
                    "职场日常",
                    "青春成长",
                    "家人亲情",
                    "演艺行业",
                    "群像叙事",
                    "旅行见闻",
                    "历史时代",
                    "魔法少女",
                    "热血燃系",
                    "创作日常",
                    "大学生活",
                    "魔法设定",
                    "社团活动",
                    "体育竞赛",
                    "追逐梦想",
                    "奇幻成长",
                )
                and not counts["s"]
            ):
                continue
        elif (
            not (counts["s"] or counts["c"])
            and n == 1
            and signals < 2
            and rank < 80
            and votes < 20
            and not (name == "多角恋" and "Love Polygon" in mg)
        ):
            continue
        ev = dict(counts, **sites)
        conf = (
            0.46
            + 0.075 * min(n, 4)
            + 0.085 * signals
            + 0.055 * max(0, len(counts) - 1)
            + 0.35 * max(0, peak - 0.46)
            + 0.025 * bool(counts["s"])
        )
        results[name] = dict(
            conf=round(min(0.97, conf), 3),
            evidence=ev,
            semantic=round(peak, 3) if n else None,
            group=H.G[name],
        )
    if "同居相处" in results:
        results.pop("共同生活", None)
    return dict(
        model=MODEL,
        read=dict(Counter(src for src, x in texts)),
        labels=results,
        content=content34.classify(w, texts),
    )


def run():
    start = time.monotonic()
    Q = read("selected.json")
    W = tag_sources.collect(Q)
    assert set(W) == set(Q)
    old = read("semantic.json") if Path("semantic.json").exists() else {}
    version = b"".join(
        (Path(__file__).parent / Path(f).name).read_bytes()
        for f in [
            __file__,
            V.__file__,
            content34.__file__,
            H.__file__,
            "base_rules34.py",
            "tag_sources.py",
        ]
    )
    seed = hashlib.sha256(version).digest()
    out = {}
    todo = {}
    signatures = {}
    for k, q in Q.items():
        texts = list(V.documents(q))
        sig = hashlib.sha256(seed + repr((W[k], texts)).encode()).hexdigest()[:24]
        if old.get(k, {}).get("signature") == sig:
            out[k] = old[k]
        else:
            todo[k] = texts
            signatures[k] = sig
    print(dt.datetime.now(), "semantic queue", len(todo), flush=True)
    if todo:
        V.load_model()
        anchors = np.concatenate(
            [V.embed([r[1] for r in RULES[j : j + 32]]) for j in range(0, len(RULES), 32)], axis=0
        ).T.copy()
        V.prepare(todo, loaded=True)
        db = V.database()
        cache = {k: np.frombuffer(b, dtype="<f2") for k, b in db.execute("select k,vec from vectors")}
        db.close()
        for i, (k, texts) in enumerate(todo.items()):
            out[k] = dict(classify(Q[k], W[k], texts, cache, anchors), signature=signatures[k])
            if i % 500 == 0:
                print("scored", i, round(time.monotonic() - start, 2), flush=True)
    assert len(out) == len(Q) and out
    save("semantic.json", {k: out[k] for k in Q})
    print(
        "finished",
        len(out),
        "labeled",
        sum(bool(v["labels"]) for v in out.values()),
        "tags",
        sum(len(v["labels"]) for v in out.values()),
        "seconds",
        round(time.monotonic() - start, 2),
    )


if __name__ == "__main__":
    run()

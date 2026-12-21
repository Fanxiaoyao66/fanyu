"""Work metadata only. Explicit category, edition caution and fan service are different axes."""

import re

WEL = re.compile(
    "卖肉|肉番|肉片|肉戏|福利(?:镜头|番|向|回|场面)|擦边(?:镜头|球|番)|色气(?:镜头|担当|满满)|(?:各种|不少|大量|全是|发|有点|满满的|很多|给的|给足|好多|一堆)福利|福利.{0,3}(?:多|拉满|管饱|真足|给足)|fan.?service",
    re.I,
)
NEG = re.compile(
    "(?:没|无|不|没什么|没有什么|不算|不怎么|并非|不是|看不到|不靠|少了|毫无|哪有|缺乏|居然没|不如|称不上|比起|除了没有|不是靠).{0,5}$|(?:原作|漫画|小说|上一季|上一部|前作|第一季|别的|以为).{0,9}$"
)
MISS = re.compile(
    "^(?:都|还|也|倒是|实在|却|根本|完全|给的|镜头|给得|一[点个]都|几乎|并|很|太|真|过于){0,4}(?:不[多足够]|[太很]?少|没|不见|无|被删|删减|基本没有|都不给|看不到|是没有|都没有)"
)


def opinion(txt):
    for frag in re.split("[，,。！!？?；;\\n]", txt):
        for m in WEL.finditer(frag):
            if NEG.search(frag[: m.start()]) or MISS.search(frag[m.end() :]):
                continue
            return True
    return False


def classify(w, texts):
    a = set(w["ag"])
    m = set(w["mg"])
    b = w["bg"]
    meta = set(w["meta"])
    flags = []
    h = "Hentai" in m or "Hentai" in a
    for site, gs in [("AniList", a), ("MAL", m)]:
        if "Hentai" in gs:
            flags.append(site + " · Hentai")
    if w["adult"]:
        flags.append("AniList · 成人标记")
    if "Erotica" in m:
        flags.append("MAL · Erotica")
    if w["nsfw"]:
        flags.append("Bangumi · NSFW")
    age = {"r18", "r-18", "18禁", "18x", "里番", "裏番", "泡面里番"}
    rating = bool(meta & age)
    if rating:
        flags.append("Bangumi · 限制级分类")
    crowd = max((b.get(k, 0) for k in age), default=0)
    if crowd:
        flags.append("Bangumi · 限制级用户标签（最高 %d 票）" % crowd)
    mature = bool(w["adult"] or "Erotica" in m or w["nsfw"] or rating)
    ec = int("Ecchi" in a) + int("Ecchi" in m)
    word = max((b.get(k, 0) for k in ("福利", "福利番", "卖肉", "肉番", "肉片", "肉")), default=0)
    core = max((b.get(k, 0) for k in ("福利番", "卖肉", "肉番", "肉片")), default=0)
    rv = sum(1 for src, txt in texts if src == "r" and opinion(txt))
    # An isolated genre, user tag or joke is not sufficient. No inferred rating from cast, romance or Nudity.
    tier = 0
    if not h:
        if ec == 2 or ec and (word >= 15 or rv >= 2 or "Erotica" in m):
            tier = 2
        elif word >= 20 and rv >= 3:
            tier = 2
        elif ec or core >= 20 or word >= 10 and rv >= 1 or rv >= 4:
            tier = 1
        if tier == 2 and (core >= 20 and rv >= 2 or word >= 20 and rv >= 4 or ec and rv >= 5):
            tier = 3
    if tier:
        if "Ecchi" in a:
            flags.append("AniList · Ecchi")
        if "Ecchi" in m:
            flags.append("MAL · Ecchi")
        if word:
            flags.append("Bangumi · 福利类标签（最高 %d 票）" % word)
        if rv:
            flags.append("短评明确提及福利 · %d 条" % rv)
    level = 3 if h else 2 if mature else 1 if tier else 0
    return dict(
        level=level,
        flags=flags,
        welfare=tier,
        mask=bool(level >= 2 or crowd),
        disputed=bool(crowd and not h),
    )

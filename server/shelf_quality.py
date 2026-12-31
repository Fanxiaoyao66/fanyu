"""Parse release labels once. A resolution is a claim in the filename, not a media probe."""

import hashlib
import json
import re
import unicodedata


DIMENSIONS = re.compile(r"(?<!\d)(\d{3,5})\s*[x×✕*]\s*(\d{3,5})(?!\d)")
PIXELS = re.compile(r"(?<!\d)(4320|2160|1440|1080|720|576|540|480|360)(?!\d|[km]b)")
RESOLUTIONS = (
    (4320, r"(?<!\d)8k(?!b)"),
    (2160, r"(?<!\d)4k(?!b)|(?<![a-z])uhd|ultra[ ._-]*hd"),
    (1440, r"(?<![a-z])[w]?qhd"),
    (1080, r"full[ ._-]*hd|(?<![a-z])fhd"),
)
SOURCE = (
    ("Remux", r"re[ ._-]*mux"),
    ("原盘", r"原盘|原盤|bdmv"),
    ("Blu-ray", r"blu[ ._-]*ray|bd[ ._-]*(?:rip|mv)|(?<![a-z])bd(?![a-z])|蓝光|藍光"),
    ("WEB-DL", r"web[ ._-]*dl"),
    ("WEBRip", r"web[ ._-]*rip"),
    ("HDTV", r"hdtv"),
    ("DVD", r"dvd"),
)
AUDIO = (
    ("TrueHD", r"true[ ._-]*hd"),
    ("Atmos", r"atmos|全景声"),
    ("DTS-HD", r"dts[ ._-]*hd"),
    ("FLAC", r"flac"),
    ("LPCM", r"lpcm"),
    ("EAC3", r"e[ ._-]*ac[ ._-]*3|ddp|dd\+"),
    ("DTS", r"dts(?![ ._-]*hd)"),
    ("AC3", r"(?<!e)ac[ ._-]*3"),
    ("AAC", r"aac"),
    ("Opus", r"opus"),
)
CODEC = (
    ("HEVC", r"hevc|[xh][ ._-]?265"),
    ("AV1", r"(?<![a-z])av1"),
    ("AVC", r"avc|[xh][ ._-]?264"),
    ("VP9", r"vp9"),
)
SUBS = (
    ("简繁", r"简繁|繁简|chs[ ._+&/-]*cht|cht[ ._+&/-]*chs"),
    ("简中", r"简(?:中|体|日|字|内)|chs|sc[ _-]?jp|gb[ _-]?jp|(?<![a-z])(?:sc|gb)(?![a-z])"),
    ("繁中", r"繁(?:中|体|體|日|字|内)|cht|big5|(?<![a-z])tc(?![a-z])"),
    ("中文", r"中文字幕|中字|中文|(?<![a-z])zh(?![a-z])"),
)


def normalized(s):
    return unicodedata.normalize("NFKC", str(s or "")).casefold()


def dimension_tier(w, h):
    if not (320 <= w <= 16384 and 180 <= h <= 8640 and 0.8 <= w / h <= 4):
        return 0
    for width, height, tier in (
        (7200, 4000, 4320),
        (3600, 1900, 2160),
        (2480, 1350, 1440),
        (1800, 1000, 1080),
        (1200, 690, 720),
        (1000, 570, 576),
        (940, 530, 540),
        (700, 450, 480),
        (550, 340, 360),
    ):
        if w >= width or h >= height:
            return tier
    return 0


def tiers(text, filename=False):
    sizes = {dimension_tier(int(w), int(h)) for w, h in DIMENSIONS.findall(text)} - {0}
    if sizes and filename:
        return sizes
    text = DIMENSIONS.sub(" ", text)
    result = sizes | set(map(int, PIXELS.findall(text)))
    if not result or not filename:
        result.update(tier for tier, pattern in RESOLUTIONS if re.search(pattern, text))
    return result


def resolution(name, path=""):
    # Explicit dimensions beat release tags in the filename. A mixed folder supplies
    # no resolution; never inherit a blanket 4K label from a 4K + 1080 pack.
    for i, text in enumerate([name, *reversed(path.strip("/").split("/"))]):
        choices = tiers(normalized(text), filename=i == 0)
        if choices:
            return next(iter(choices)) if len(choices) == 1 else 0
    return 0


def first(text, patterns):
    return next((label for label, regex in patterns if re.search(regex, text)), "")


def hdr(text):
    if re.search(r"(?<![a-z])sdr(?![a-z])", text):
        return "SDR"
    dv = re.search(
        r"do[ ._-]*vi(?:sion)?|dolby[ ._-]*vision|(?<![a-z])dv(?![a-z])|杜比视界|杜比視界", text
    )
    dynamic = first(
        text,
        (
            ("HDR10+", r"hdr[ ._-]*10(?:\+|plus)"),
            ("HDR10", r"hdr[ ._-]*10"),
            ("HDR", r"hdr"),
            ("HLG", r"hlg"),
        ),
    )
    return " / ".join(v for v in ("DoVi" if dv else "", dynamic) if v)


def audio(text):
    tracks = [label for label, pattern in AUDIO if re.search(pattern, text)]
    if "EAC3" in tracks and "AC3" in tracks:
        tracks.remove("AC3")
    channels = re.search(r"(?<!\d)(7\.1(?:\.4)?|5\.1|2\.0)(?!\d|\s*[km]b)", text)
    if channels:
        tracks.append(channels[1])
    if re.search(r"双音轨|雙音軌|多音轨|多音軌|国日双语|dual[ ._-]*audio|multi[ ._-]*audio", text):
        tracks.append("多音轨")
    return " ".join(tracks)


def subs(text):
    if re.search(r"无字|無字|无字幕|無字幕", text):
        return "无字幕"
    lang = first(text, SUBS)
    mode = first(text, (("内嵌", r"内嵌|內嵌|硬字幕"), ("内封", r"内封|內封|软字幕")))
    return lang + mode


def bitrate(name, size, minutes, is_video):
    advertised = re.search(r"(?<![\d.])(\d{1,4}(?:\.\d+)?)\s*([mk])(?:b(?:it)?(?:ps|/s))", name)
    if advertised:
        rate = float(advertised[1]) / (1000 if advertised[2] == "k" else 1)
        if 1 <= rate <= 500:
            return f"{rate:g} Mbps", rate
    # This estimates total throughput including audio. Archive size is not video size.
    if (
        is_video
        and minutes
        and str(minutes).replace(".", "", 1).isdigit()
        and 1 <= float(minutes) <= 1440
    ):
        rate = size * 8 / (60_000_000 * float(minutes))
        if 0.05 <= rate <= 500:
            return f"≈{rate:.1f} Mbps", rate
    return "", 0


def annotate(v, quality="auto", group="", minutes=None, pin="", external=""):
    """Add private sorting metadata and a whitelist of UI attributes to a candidate."""
    name = normalized(v["name"])
    path = normalized(v["folderPath"])
    tier = resolution(name, path)
    leaf = path.rsplit("/", 1)[-1]
    # A conflicting or mixed folder does not describe this particular encode.
    leaf_tiers = tiers(leaf)
    if len(leaf_tiers) > 1 or leaf_tiers and tier not in leaf_tiers:
        leaf = ""
    tags = name + " " + leaf
    dynamic = hdr(name) or hdr(leaf)
    source = first(name, SOURCE) or first(leaf, SOURCE)
    tracks = audio(name) or audio(leaf)
    codec = first(name, CODEC) or first(leaf, CODEC)
    depth = first(
        tags,
        (("12bit", r"12[ ._-]*bit"), ("10bit", r"10[ ._-]*bit|hi10p|ma10p"), ("8bit", r"8[ ._-]*bit")),
    )
    video = v["kind"] == "video"
    rate_label, rate = bitrate(name, v["size"], minutes, video)
    subtitle = subs(name) or subs(leaf)
    if external:
        subtitle = " / ".join(s for s in (subtitle if subtitle != "无字幕" else "", external) if s)
    resolution_label = {4320: "8K", 2160: "4K"}.get(tier, f"{tier}P" if tier else "")
    v["details"] = dict(
        resolution=resolution_label,
        hdr=dynamic,
        sourceType=source,
        audio=tracks,
        codec=" ".join(t for t in (codec, depth) if t),
        bitrate=rate_label,
        subtitle=subtitle,
        external=bool(external),
    )
    group = "".join(ch for ch in normalized(group) if ch.isalnum())
    v["rank"] = (
        tier == {"4k": 2160, "1080": 1080}.get(quality, -1),
        tier,
        "DoVi" in dynamic,
        "HDR10+" in dynamic,
        bool(dynamic and dynamic != "SDR"),
        source in ("Remux", "原盘"),
        source == "Blu-ray",
        depth in ("10bit", "12bit"),
        depth == "12bit",
        any(s in tracks for s in ("TrueHD", "DTS-HD", "FLAC", "LPCM", "Atmos")),
        "7.1" in tracks,
        "5.1" in tracks,
        "多音轨" in tracks,
        int(rate // 2),
        bool(group and group in "".join(ch for ch in tags if ch.isalnum())),
        bool(pin and pin == v.get("release")),
        "简" in subtitle,
        "中" in subtitle,
        bool(subtitle and subtitle != "无字幕"),
        video,
        rate,
        v["size"],
    )
    return v


def version_id(work_id, episode, v):
    data = [
        str(work_id),
        episode,
        v["link"],
        v["folder"],
        v["folderPath"],
        str(v["fid"]),
        v["name"],
        v["size"],
        v["kind"],
        v["number"],
        v["season"],
    ]
    return hashlib.sha256(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()[:32]

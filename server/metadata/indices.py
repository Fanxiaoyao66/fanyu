"""Build a compact Chinese/Japanese index from the weekly Bangumi archive."""

from sources import *
import zipfile, sqlite3, unicodedata
from collections import defaultdict


def archive():
    data = {}
    chars = {}
    casts = defaultdict(list)
    needed = set()
    with zipfile.ZipFile("bgm.zip") as z:
        for line in z.open("subject.jsonlines"):
            if not b'"type":2,' in line[:100] and not b'"type": 2,' in line[:100]:
                continue
            v = json.loads(line)
            if v["type"] != 2:
                continue
            names = (
                re.findall(r"\[([^]\n]+)\]", v["infobox"].split("|别名=", 1)[-1].split("}", 1)[0])
                if "|别名=" in v["infobox"]
                else []
            )
            data[v["id"]] = dict(
                bg=v["id"],
                cn=v["name_cn"],
                jp=v["name"],
                alias=names[:20],
                date=v.get("date") or "",
                platform=v["platform"],
                score=v["score"],
                count=sum((v.get("score_details") or {}).values()),
                summary=(v.get("summary") or "")[:900],
                tags=[s["name"] for s in (v.get("tags") or [])[:18]],
            )
        assert len(data) > 5000, len(data)
        for line in z.open("subject-characters.jsonlines"):
            v = json.loads(line)
            if v["subject_id"] in data and v["type"] == 1:
                casts[v["subject_id"]].append((v["order"], v["character_id"]))
        for k in casts:
            casts[k] = [i for _, i in sorted(casts[k])[:4]]
            needed.update(casts[k])
        for line in z.open("character.jsonlines"):
            v = json.loads(line)
            if v["id"] in needed and v["summary"]:
                summary = re.sub(r"\s+", " ", v["summary"])
                if len(summary) > 8:
                    chars[v["id"]] = [v["name"], summary[:320]]
        for k in data:
            data[k]["chars"] = [chars[i] for i in casts[k] if i in chars]
    save("bg.json", list(data.values()))
    print("archive", len(data), len(chars))


if __name__ == "__main__":
    archive()

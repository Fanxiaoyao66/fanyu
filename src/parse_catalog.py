#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 0 - ingest a catalog of anime into a clean catalog.json: a flat list of
{name, link, extra, raw}. The `link` is opaque to anime-taste (a download/share URL,
a magnet, an id...) and is just carried through to the final recommendations so your
downstream tool (e.g. quark-tracker) can act on it.

Supported inputs (auto-detected from the file extension of paths.catalog_source):
  .docx  -- a Word table exported from an online sheet (e.g. kdocs/Google Docs).
            Handles links stored as HYPERLINK field codes, not just visible text.
  .csv   -- columns: name,link   (header optional; 'quark'/'url' accepted for link)
  .json  -- already a list of {name, link} (or {name, quark}) -- normalized & deduped.

Usage:  python3 src/parse_catalog.py [--config config.json]
"""
import sys, os, re, json, csv, zipfile
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from taste_core import load_config, save_json  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

URL_RE = re.compile(r"(?:https?://)?(?:pan\.quark\.cn/s/[A-Za-z0-9]+|[A-Za-z0-9.\-]+\.[a-z]{2,}/[^\s\"'<>]+)")
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def _norm_url(u):
    return u if u.startswith("http") else "https://" + u


def parse_docx(path):
    z = zipfile.ZipFile(path)
    doc = z.read("word/document.xml").decode("utf-8")
    rels = ""
    if "word/_rels/document.xml.rels" in z.namelist():
        rels = z.read("word/_rels/document.xml.rels").decode("utf-8")
    relmap = {}
    for m in re.finditer(r"<Relationship\b[^>]*>", rels):
        rid = re.search(r'Id="([^"]+)"', m.group(0))
        tgt = re.search(r'Target="([^"]+)"', m.group(0))
        if rid and tgt:
            relmap[rid.group(1)] = tgt.group(1)
    root = ET.fromstring(doc)

    def text_of(el):
        return "".join(t.text or "" for t in el.iter(W + "t"))

    def links_of(el):
        # search the cell's FULL xml so HYPERLINK field codes in <w:instrText> are caught
        out = [m.group(0) for m in URL_RE.finditer(ET.tostring(el, encoding="unicode"))]
        for h in el.iter(W + "hyperlink"):
            rid = h.get(R + "id")
            if rid and rid in relmap and relmap[rid].startswith("http"):
                out.append(relmap[rid])
        seen, res = set(), []
        for u in out:
            n = _norm_url(u)
            if n not in seen:
                seen.add(n)
                res.append(n)
        return res

    entries = []
    for tc in root.iter(W + "tc"):  # each table cell ~ one anime
        txt = text_of(tc)
        lks = links_of(tc)
        if not lks:
            continue
        name = URL_RE.sub("", txt).strip(" \t\r\n-—|·")
        entries.append({"name": name, "link": lks[0], "extra": lks[1:], "raw": txt.strip()})
    return entries


def parse_csv(path):
    entries = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    if not rows:
        return entries
    header = [c.strip().lower() for c in rows[0]]
    has_header = ("name" in header) or any(h in header for h in ("link", "quark", "url"))
    li = 0
    if has_header:
        ni = header.index("name") if "name" in header else 0
        li = next((header.index(h) for h in ("link", "quark", "url") if h in header), 1)
        rows = rows[1:]
    else:
        ni = 0
    for r in rows:
        if not r or not r[ni].strip():
            continue
        link = r[li].strip() if len(r) > li else ""
        entries.append({"name": r[ni].strip(), "link": link, "extra": [], "raw": ",".join(r)})
    return entries


def parse_json(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    out = []
    for e in data:
        out.append({
            "name": (e.get("name") or "").strip(),
            "link": e.get("link") or e.get("quark") or "",
            "extra": e.get("extra") or [],
            "raw": e.get("raw") or e.get("name") or "",
        })
    return out


def main():
    cfg_path = None
    for i, a in enumerate(sys.argv):
        if a == "--config" and i + 1 < len(sys.argv):
            cfg_path = sys.argv[i + 1]
    cfg = load_config(cfg_path)
    src = cfg["_paths"].get("catalog_source")
    out = cfg["_paths"]["catalog"]
    if not src or not os.path.exists(src):
        print("catalog_source not found: %s" % src)
        print("Put your catalog there (.docx/.csv/.json) and set paths.catalog_source in config.json.")
        sys.exit(1)
    ext = os.path.splitext(src)[1].lower()
    entries = {"docx": parse_docx, "csv": parse_csv, "json": parse_json}.get(ext.lstrip("."), parse_csv)(src) \
        if ext.lstrip(".") in ("docx", "csv", "json") else parse_csv(src)

    seen, clean = set(), []
    for e in entries:
        key = e["link"] or e["name"]
        if key in seen:
            continue
        seen.add(key)
        clean.append(e)

    save_json(clean, out)
    empties = sum(1 for e in clean if not e["name"])
    print("source: %s (%s)" % (os.path.basename(src), ext))
    print("parsed %d entries (deduped); %d with empty name -> %s" % (len(clean), empties, out))
    for e in clean[:15]:
        print("  %-40s %s" % (e["name"][:40], e["link"]))


if __name__ == "__main__":
    main()

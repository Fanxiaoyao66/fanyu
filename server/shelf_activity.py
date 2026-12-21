"""Private bookmarks and browsing history. Calls are authenticated and serialized by State."""

import json, re
from shelf_wait import Reject


class Activity:
    def __init__(self, folder, write):
        self.path = folder / "browsing.json"
        self.write = write
        self.data = (
            json.loads(self.path.read_bytes())
            if self.path.is_file()
            else dict(v=0, saved=[], recent=[], removed=[], ranks={}, epoch="", receipts=[])
        )

    def snapshot(self, since=None):
        d = self.data
        if type(since) is int and since == d["v"]:
            return {"v": d["v"]}
        return {key: d[key] for key in ("v", "saved", "recent", "epoch")}

    def handle(self, req, idx):
        kind = req.get("op")
        if kind == "get":
            return self.snapshot(req.get("since"))
        old = self.data
        d = {**old}

        def valid(n):
            return type(n) is int and 0 < n < 10**9

        if kind in ("seedSaved", "seedRecent"):
            # The existing HTTP request budget is 300 bytes. Imports are small, repeatable batches.
            ids = req.get("ids")
            if not isinstance(ids, list) or not 1 <= len(ids) <= 20 or not all(valid(i) for i in ids):
                raise Reject("旧记录格式有误")
            ids = list(dict.fromkeys(i for i in ids if str(i) in idx))
            if kind == "seedSaved":
                seen = set(d["saved"]) | set(d["removed"])
                d["saved"] = [i for i in ids if i not in seen] + d["saved"]
            else:
                start = req.get("start")
                if type(start) is not int or not 0 <= start < 150:
                    raise Reject("历史顺序有误")
                if not d["epoch"]:
                    # Old browsers have order but no timestamps. Interleave by local rank behind live views.
                    ranks = d["ranks"].copy()
                    live = [i for i in d["recent"] if str(i) not in ranks]
                    for pos, i in enumerate(ids, start):
                        if i not in live:
                            ranks[str(i)] = min(ranks.get(str(i), 150), pos)
                    d["recent"] = (live + [int(i) for i in sorted(ranks, key=ranks.get)])[:150]
                    d["ranks"] = {str(i): ranks[str(i)] for i in d["recent"] if str(i) in ranks}
        elif kind in ("save", "remove", "visit", "clear"):
            uid = req.get("uid")
            if not isinstance(uid, str) or not re.fullmatch("[a-f0-9]{24,48}", uid):
                raise Reject("操作编号有误")
            if uid in old["receipts"]:
                return self.snapshot()
            i = req.get("id")
            if kind != "clear":
                if not valid(i):
                    raise Reject("作品编号有误")
                if str(i) not in idx and not (kind == "remove" and i in d["saved"]):
                    raise Reject("作品资料正在更新")
            if kind in ("save", "remove"):
                if kind == "save":
                    if i not in d["saved"]:
                        d["saved"] = d["saved"] + [i]
                    if i in d["removed"]:
                        d["removed"] = [n for n in d["removed"] if n != i]
                else:
                    d["saved"] = [n for n in d["saved"] if n != i]
                    if i not in d["removed"]:
                        d["removed"] = d["removed"] + [i]
            elif kind == "clear":
                d.update(recent=[], ranks={}, epoch=uid)
            elif req.get("epoch", d["epoch"]) == d["epoch"]:
                d["recent"] = ([i] + [n for n in d["recent"] if n != i])[:150]
                d["ranks"] = {
                    str(n): d["ranks"][str(n)] for n in d["recent"][1:] if str(n) in d["ranks"]
                }
            # Retried POSTs must not undo a later action, especially a clear or removal on another device.
            d["receipts"] = (d["receipts"] + [uid])[-1024:]
        else:
            raise Reject("不支持此操作")
        if d != old:
            d["v"] = old["v"] + 1
            self.write(self.path, d)
            self.data = d
        return {"v": self.data["v"]} if kind.startswith("seed") else self.snapshot()

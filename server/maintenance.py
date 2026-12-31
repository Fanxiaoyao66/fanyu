"""Single writer for scheduled imports. The crawler only reads directory metadata."""

import json, os, subprocess, threading, sys, time
import kdocs_sync
import shelf_history as history
from pathlib import Path
from settings import APP, DATA, PR, STORE
from shelf_sync import write
from shelf_wait import Reject

META = DATA / "anime-meta"
REPORT = PR / "maintenance.json"
PICKS = PR / "picks.json"
MODEL = META / "bge"
TASKS = {
    "refresh": "更新元数据",
    "series": "识别系列",
    "recommend": "生成推荐",
    "kdocs": "同步金山文档",
}


def load(path):
    try:
        return json.loads(path.read_bytes())
    except (ValueError, OSError):
        return {}


class Maintenance:
    def __init__(self, manager):
        self.owner = manager
        self.lock = threading.RLock()
        self.closed = threading.Event()
        self.crawler = None
        self.running = ""
        self.stage = ""
        self.results = load(REPORT)
        self.next_scan = 0
        self.next_weekly = 0

    def start(self):
        threading.Thread(target=self.schedule, daemon=True).start()

    def stop(self):
        self.closed.set()
        with self.lock:
            self.stop_scan()

    def stop_scan(self):
        if self.crawler and self.crawler.poll() is None:
            self.crawler.terminate()
            try:
                self.crawler.wait(timeout=6)
            except subprocess.TimeoutExpired:
                self.crawler.kill()
                self.crawler.wait()
        self.crawler = None

    def scan(self, reset=False):
        if not self.owner.config.get("scan") or not self.owner.linked():
            raise Reject("请先绑定夸克并保存巡检开关")
        if reset:
            self.stop_scan()
        self.next_scan = time.time() + 300
        self.crawler = subprocess.Popen(
            [sys.executable, str(APP / "shelf_crawl.py")] + (["--resume"] if reset else []),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def snapshot(self):
        inventory = load(STORE / "inventory/status.json")
        return dict(
            running=self.running,
            stage=self.stage,
            results=self.results.copy(),
            scanning=bool(self.crawler and self.crawler.poll() is None),
            inventory={
                k: inventory[k]
                for k in (
                    "total",
                    "states",
                    "reason",
                    "at",
                    "interval",
                    "retryAt",
                    "nextDue",
                    "isolated",
                    "omitted",
                    "until",
                )
                if k in inventory
            },
            model=all((MODEL / n).is_file() for n in ("model_quantized.onnx", "tokenizer.json")),
            full=(META / "semantic.json").is_file(),
            picks=len(self.picks()["ids"]),
        )

    def picks(self):
        return {"ids": load(PICKS).get("ids", [])}

    def launch(self, name, *, kind="manual", target=None):
        with self.lock:
            if self.closed.is_set() or self.owner.restarting:
                raise Reject("正在应用设置")
            if name == "retryScan":
                if self.owner.quark.phase != "valid":
                    raise Reject("请先检查夸克登录状态，确认有效后再继续")
                self.scan(True)
                return {"message": "已请求继续巡检"}
            if self.running:
                raise Reject("已有后台任务在执行")
            if name == "series" and not (META / "semantic.json").is_file():
                raise Reject("请先完成一次元数据更新")
            if name not in TASKS:
                raise Reject("不支持此任务")
            rid = kdocs_sync.start(kind, target) if name == "kdocs" else None
            self.running = name
            self.stage = TASKS[name]
            if rid:
                worker = threading.Thread(target=self.weekly, args=(rid, kind, target), daemon=True)
            else:
                worker = threading.Thread(target=self.run, args=(name,), daemon=True)
            worker.start()
            return {"message": self.stage + "已启动"}

    def weekly(self, rid, kind, target):
        def phase(label):
            self.stage = label

        ok = False
        message = "同步失败，请查看同步记录"
        try:
            message = kdocs_sync.execute(self.owner.state, rid, kind, target, phase)
            ok = True
        except Reject as exc:
            message = str(exc)
        finally:
            with self.lock:
                self.next_weekly = 0
                self.results["kdocs"] = dict(time=history.now(), ok=ok, message=message)
                # Readers use running as the completion flag. Publish the
                # result before clearing it, even if the report cannot be saved.
                try:
                    write(REPORT, self.results)
                finally:
                    self.running = self.stage = ""

    def run(self, name):
        commands = {
            "refresh": [
                ("准备中文 BGE 模型", "prepare_model.py"),
                ("匹配四站资料和生成标签", "metadata/refresh.py"),
                ("构建目录和缓存封面", "shelf_build.py"),
            ],
            "series": [("核对分季和片源", "shelf_series.py", "--publish")],
            "recommend": [("分析口味", "personal_picks.py")],
        }
        ok = partial = False
        try:
            for label, script, *args in commands[name]:
                self.stage = label
                result = subprocess.run(
                    [sys.executable, str(APP / script), *args],
                    cwd=APP,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=21600,
                )
                # refresh.py returns 2 only after publishing with some sources unavailable.
                if script == "metadata/refresh.py" and result.returncode == 2:
                    partial = True
                elif result.returncode:
                    raise RuntimeError()
            self.owner.state.pending.set()
            ok = True
        except Exception:
            pass
        finally:
            with self.lock:
                self.results[name] = dict(
                    time=int(time.time()),
                    ok=ok,
                    message=(
                        "资料已更新，部分来源暂不可用"
                        if partial and ok
                        else TASKS[name] + "完成"
                        if ok
                        else self.stage + "失败，请检查网络、存储或服务配置"
                    ),
                )
                self.running = self.stage = ""
                write(REPORT, self.results)

    def schedule(self):
        while not self.closed.wait(5):
            if self.owner.restarting:
                break
            c = self.owner.config

            def due(n, seconds):
                last = self.results.get(n, {})
                return time.time() - last.get("time", 0) > (
                    seconds if last.get("ok", True) else max(1800, seconds // 12)
                )

            try:
                with self.lock:
                    if self.closed.is_set():
                        return
                    if (
                        c["scan"]
                        and time.time() >= self.next_scan
                        and (not self.crawler or self.crawler.poll() is not None)
                    ):
                        self.scan()
                    if self.running:
                        continue
                    if c.get("kdocs") and history.now() >= self.next_weekly:
                        with history.connect() as db:
                            self.next_weekly = kdocs_sync.scheduled_at(db, history.now())
                        if history.now() >= self.next_weekly:
                            self.launch("kdocs", kind="weekly")
                            continue
                    if c["recommend"] and due("recommend", 21600):
                        self.launch("recommend")
                    elif c["refresh"] and due("refresh", 86400):
                        self.launch("refresh")
                    elif c["scan"] and (META / "semantic.json").is_file() and due("series", 900):
                        self.launch("series")
            except (OSError, Reject):
                self.next_scan = time.time() + 300

#!/usr/bin/env python3
"""图鉴 + 管理页的本地服务。替代 http.server：既发静态页，又提供本地 API。

    python server.py            # 127.0.0.1:8777，前台运行
    python server.py &          # 或后台

API（都只允许本机）：
  GET  /api/state        → items、schema、待审条目、清理候选
  POST /api/add          → {url, frames?, limit?}  后台跑 ingest.py，返回 job id
  GET  /api/job          → 当前收录任务的状态和日志
  POST /api/review       → {id, accept}           待审条目通过/退回（退回=归档并删图）
  POST /api/cleanup      → {remove: [photos/...], archive: [item id]}  执行清理
  POST /api/keep         → {rels: [photos/...]}  人眼确认是人像，不再列为清理候选
  GET  /api/cleanup      → 让清理候选在后台重新全量扫描
"""
import json
import os
import subprocess
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # lib/
HERE = ROOT / "scripts"
sys.path.insert(0, str(HERE))
import paths  # noqa: E402
PORT = 8777
sys.path.insert(0, str(HERE))

import imagehash  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from figure import analyze as figure_analyze  # noqa: E402
from photo_detect import framey  # noqa: E402

DUP_HASH = 6
MIN_STD = 8.0
CLEANUP_CACHE = paths.data_root() / "cleanup_cache.json"
# 人眼认为没问题、不该再被自动判为「没有人像」的图（清理页「其实是人像」写进来）
KEEP_FILE = paths.data_root() / "cleanup_keep.json"


def load_kept():
    return set(json.loads(KEEP_FILE.read_text("utf-8"))) if KEEP_FILE.exists() else set()


def items_path():
    p = paths.items_path()
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        seed = ROOT / "data/items.seed.json"
        p.write_text(seed.read_text() if seed.exists() else "[]")
    return p


def load_items():
    return json.loads(items_path().read_text())


def save_items(items):
    # 先写临时文件再原子替换：页面/后台扫描随时在读，不能让它读到写了一半的 JSON
    p = items_path()
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), "utf-8")
    os.replace(tmp, p)


def load_schema():
    return json.loads(paths.SCHEMA.read_text())


# —— 清理候选（与 purge.py 同判据，但只报告不执行）——

_STD = {}


def std_of(p):
    """同一个文件只算一次（清理扫描期间反复重算也很快）。"""
    st = p.stat()
    k = (str(p), st.st_mtime_ns, st.st_size)
    if k not in _STD:
        im = Image.open(p).convert("L").resize((96, 64))
        _STD[k] = float(np.asarray(im, np.float32).std())
    return _STD[k]


def cleanup_candidates(items=None):
    items = items if items is not None else load_items()
    any_people = False
    checked = []
    cands = []  # {item, rel, reason}
    for it in items:
        if not it.get("images"):
            continue
        seen = []  # (rel, phash)，只放当前图之前的图——重复对里只标后出现的
        for r in it["images"]:
            p = paths.resolve_rel(r)
            if it.get("marks", {}).get(r) not in (None, "auto"):
                seen.append((r, None))
                continue
            reason = None
            if not p.exists():
                reason = "文件不存在"
            else:
                try:
                    if std_of(p) < MIN_STD:
                        reason = "空白/纯色"
                    elif framey(Image.open(p)):
                        reason = "屏幕/幻灯片/软件窗口"
                    else:
                        f = figure_analyze(p)
                        if f["people"]:
                            any_people = True
                except Exception as ex:
                    reason = f"读不出来（{ex}）"
            checked.append((it, r, reason))
            if reason:
                cands.append({"id": it["id"], "rel": r, "reason": reason})
                continue
            # 同条目重复：与前面出现过的图比，重复对里只标后一张
            h = imagehash.phash(Image.open(p))
            twin = next((o for o, oh in seen if oh is not None and int(h - oh) <= DUP_HASH), None)
            if twin:
                cands.append({"id": it["id"], "rel": r, "reason": f"与 {twin.split('/')[-1]} 是同一张"})
                continue
            seen.append((r, h))
    # 无人像：库里还有人像时才提议删风景/静物
    kept = load_kept()
    for it, r, reason in checked:
        if reason or r in kept:
            continue
        if any_people and it.get("marks", {}).get(r) in (None, "auto"):
            f = figure_analyze(paths.resolve_rel(r))
            if not f["keep"] and not f["people"]:
                cands.append({"id": it["id"], "rel": r, "reason": "没有人像（风景/静物）"})
    # 去重（同一条可能命中多个原因，留第一个）
    out, seenkeys = [], set()
    for c in cands:
        k = (c["id"], c["rel"])
        if k not in seenkeys:
            seenkeys.add(k)
            out.append(c)
    return out, any_people


# —— 清理候选缓存：framey + figure 要跑全部原图（一条约 70 秒），绝不能放在请求里 ——
# 每次请求都现算是旧版前端「所有页面一片空白」的根因：浏览器并发几个
# /api/state，每个都重算一遍，请求越积越多，页面等到超时就白屏。
# 现在 /api/state 只读缓存；只有图库清单（条目的图集合）变了才在后台重算。

def library_key(items):
    return [[it["id"], list(it.get("images") or [])] for it in items]


class CleanupCache:
    def __init__(self):
        self.lock = threading.Lock()
        self.result = None   # {"key": ..., "candidates": [...], "peopleInLibrary": bool}
        self.busy = False
        self.wake = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()

    def get(self):
        with self.lock:
            return self.result

    def request(self, items):
        """清单变了：返回 True 表示已排队重算，False 表示不需要/已经算过。"""
        key = library_key(items)
        with self.lock:
            if self.busy or (self.result and self.result["key"] == key):
                return False
            self.busy = True
        self.wake.set()
        return True

    def _run(self):
        while True:
            self.wake.wait()
            self.wake.clear()
            # 图库正在收录时清单条条都在变，最多连算两趟，之后等下次 /api/state 再排，
            # 免得整批入库时后台反复空转把 CPU 吃满
            for round_ in range(2):
                items = load_items()
                try:
                    cands, people = cleanup_candidates(items)
                    _save_cache({"key": library_key(items), "candidates": cands, "peopleInLibrary": people})
                finally:
                    with self.lock:
                        self.busy = False
                try:
                    if self.result["key"] == library_key(load_items()):
                        break
                except (json.JSONDecodeError, OSError):
                    break  # 恰好读到写盘：等下一次 /api/state
                if round_ == 1:
                    break
                with self.lock:
                    self.busy = True


CLEAN = CleanupCache()


def drop_from_cache(rels):
    """删图后立刻把结果里的这些候选划掉：页面马上反应，不必等全量重扫。"""
    rels = set(rels)
    with CLEAN.lock:
        res = dict(CLEAN.result) if CLEAN.result else None
    if not res:
        return
    res["key"] = None  # 清单已变，下次后台扫描一定会重算
    res["candidates"] = [c for c in res["candidates"] if c["rel"] not in rels]
    _save_cache(res)


def _save_cache(res):
    with CLEAN.lock:
        CLEAN.result = res
    tmp = CLEANUP_CACHE.with_name(CLEANUP_CACHE.name + ".tmp")
    tmp.write_text(json.dumps(res, ensure_ascii=False), "utf-8")
    os.replace(tmp, CLEANUP_CACHE)


# —— 收录任务 ——（同一时间只跑一个；抖音限速逻辑在 ingest.py 里）

class Job:
    def __init__(self):
        self.proc = None
        self.log = []
        self.done = True
        self.ok = None
        self.lock = threading.Lock()

    def start(self, url, frames, limit, favorites=False):
        with self.lock:
            if not self.done:
                return False
            self.done, self.ok = False, None
            self.log = []
        def work():
            cmd = [sys.executable, "-I", str(HERE / "ingest.py")] + ([] if favorites else [url])
            if favorites:
                cmd.append("--favorites")
            if frames:
                cmd += ["--frames", str(frames)]
            if limit:
                cmd += ["--limit", str(limit)]
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, cwd=str(ROOT.parent))
            self.proc = p
            for line in p.stdout:
                with self.lock:
                    self.log.append(line.rstrip())
                    if len(self.log) > 400:
                        self.log = self.log[-400:]
            p.wait()
            with self.lock:
                self.done, self.ok = True, p.returncode == 0
        threading.Thread(target=work, daemon=True).start()
        return True


JOB = Job()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == "/api/state":
            return self._api_state()
        if u.path == "/api/cleanup":  # 管理页「重新扫描」：主动排队一次全量扫描
            CLEAN.request(load_items())
            return self._json({"ok": True})
        if u.path.startswith("/api/"):
            return self._json({"error": "not found"}, 404)
        # 静态文件：lib/ 里的页面与脚本 + /photos/ 映射到个人数据目录
        # + /data/items.json 映射到个人库（迁移后它不在 lib/ 里了）。
        # 三条路径都做越界校验：resolve() 之后必须仍在各自根目录之内。
        rel = u.path.lstrip("/") or "index.html"
        if rel.startswith("photos/"):
            base = paths.photos_root().resolve()
            f = (base / rel[len("photos/"):]).resolve()
        elif rel == "data/items.json":
            f = paths.items_path().resolve()
            base = f.parent
        else:
            base = ROOT.resolve()
            f = (base / rel).resolve()
        if not f.is_file() or base not in f.parents:
            return self._json({"error": "not found"}, 404)
        ctype = {".html": "text/html; charset=utf-8", ".json": "application/json",
                 ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
                 ".webp": "image/webp", ".css": "text/css", ".js": "text/javascript",
                 ".csv": "text/csv"}.get(f.suffix.lower(), "application/octet-stream")
        body = f.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def _api_state(self):
        items = load_items()
        pending = [it for it in items if it.get("review")]
        CLEAN.request(items)
        res = CLEAN.get()
        stale = res is None or res["key"] != library_key(items)
        return self._json({
            "items": items, "schema": load_schema(),
            "pending": [it["id"] for it in pending],
            "cleanup": {
                "candidates": (res or {}).get("candidates", []),
                "peopleInLibrary": (res or {}).get("peopleInLibrary", False),
                "scanning": CLEAN.busy or stale,
            },
            "job": {"running": not JOB.done, "ok": JOB.ok, "log": JOB.log},
        })

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        if self.client_address[0] not in ("127.0.0.1", "::1"):
            return self._json({"error": "local only"}, 403)
        body = self._read_body()
        if u.path == "/api/add":
            url = (body.get("url") or "").strip()
            if body.get("favorites"):
                url = url or "https://www.douyin.com/favorites"
            elif not url:
                return self._json({"error": "需要链接"}, 400)
            ok = JOB.start(url, body.get("frames"), body.get("limit"),
                           favorites=bool(body.get("favorites")))
            return self._json({"ok": ok, "error": None if ok else "已有任务在跑"})
        if u.path == "/api/keep":  # 清理页「其实是人像」：以后不再当作无人像候选
            kept = load_kept() | set(body.get("rels") or [])
            KEEP_FILE.write_text(json.dumps(sorted(kept), ensure_ascii=False, indent=1), "utf-8")
            drop_from_cache(body.get("rels") or [])
            return self._json({"ok": True})
        if u.path == "/api/review":
            items = load_items()
            it = next((i for i in items if i["id"] == body.get("id")), None)
            if not it:
                return self._json({"error": "条目不存在"}, 404)
            if body.get("accept"):
                it["review"] = False
                save_items(items)
                return self._json({"ok": True})
            # 退回：从列表移除，图片文件一起删
            gone = list(it.get("images", []))
            for r in gone:
                p = paths.resolve_rel(r)
                if p.exists():
                    p.unlink()
                d = p.parent
                if d.exists() and not any(d.iterdir()):
                    d.rmdir()
            items.remove(it)
            save_items(items)
            drop_from_cache(gone)
            return self._json({"ok": True})
        if u.path == "/api/cleanup":
            remove = set(body.get("remove") or [])
            archive_ids = set(body.get("archive") or [])
            if not remove and not archive_ids:
                return self._json({"error": "没有勾选任何项"}, 400)
            items = load_items()
            kept = []
            for it in items:
                if it["id"] in archive_ids:
                    for r in it.get("images", []):
                        paths.resolve_rel(r).unlink(missing_ok=True)
                    continue
                if it.get("images"):
                    it["images"] = [r for r in it["images"] if r not in remove]
                    it["marks"] = {r: m for r, m in it.get("marks", {}).items() if r in it["images"]}
                    it["people"] = {r: f for r, f in it.get("people", {}).items() if r in it["images"]}
                kept.append(it)
            for r in remove:
                paths.resolve_rel(r).unlink(missing_ok=True)
            # 不再被引用的图清理掉；没有图的条目归档
            referencing = {r for it in kept for r in it.get("images", [])}
            for p in paths.photos_root().glob("*/*.jpg"):
                rel = f"photos/{p.parent.name}/{p.name}"
                if rel not in referencing:
                    p.unlink()
            for d in {p.parent for p in paths.photos_root().glob("*/*.jpg")}:
                if d.exists() and not any(d.iterdir()):
                    d.rmdir()
            kept = [it for it in kept if it.get("images") or not it.get("duration")]
            save_items(kept)
            drop_from_cache(remove)
            return self._json({"ok": True, "removed": len(remove), "archived": len(archive_ids)})
        return self._json({"error": "not found"}, 404)


def main():
    if CLEANUP_CACHE.exists():
        CLEAN.result = json.loads(CLEANUP_CACHE.read_text("utf-8"))
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"图鉴与管理页：http://127.0.0.1:{PORT}/index.html", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()

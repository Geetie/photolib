#!/usr/bin/env python3
"""通用采集器：任何 yt-dlp 支持的站点（YouTube / X / Instagram / 小红书 / 抖音网页版…）。

    单条作品   discover → 1 个 Ref
    作者主页   discover → yt-dlp --flat-playlist 展开成多个 Ref
    fetch      用 yt-dlp 下载视频流到 workdir，交给 ingest 抽帧

这是默认采集器，也是兜底：别的插件都不认的链接归它。
yt-dlp 拿不到媒体时（站点要登录、403）返回 None，调用方跳过这一条。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from .base import Collector, Post, Ref

# yt-dlp 解 YouTube 签名要 JS 运行时。按 PHOTOLIB_NODE → PATH → 常见安装位置找；
# 都找不到就不传 --js-runtimes（yt-dlp 退回纯 Python 实现，只是部分站点会失败）。
_NODE_CANDIDATES = (
    "/opt/homebrew/bin/node",
    "/usr/local/bin/node",
    "~/.local/opt/node/bin/node",
)

_BROWSER_DIRS = {
    "chrome": "Google/Chrome", "chromium": "Chromium", "safari": "",
    "edge": "Microsoft Edge", "firefox": "Firefox", "brave": "BraveSoftware/Brave-Browser",
}


def find_node() -> Path | None:
    env = os.environ.get("PHOTOLIB_NODE")
    if env and Path(env).expanduser().exists():
        return Path(env).expanduser()
    hit = shutil.which("node")
    if hit:
        return Path(hit)
    for c in _NODE_CANDIDATES:
        p = Path(c).expanduser()
        if p.exists():
            return p
    return None


def _has_browser(name: str) -> bool:
    home = Path.home()
    if name == "safari":
        return (home / "Library/Cookies/Cookies.binarycookies").exists()
    d = home / "Library/Application Support" / _BROWSER_DIRS.get(name, name)
    return any(d.glob("*/Cookies")) or any(d.glob("*/cookies.sqlite"))


def slug(s: str, fallback: str = "item") -> str:
    s = re.sub(r"[^A-Za-z0-9_-]+", "", s or "")
    return s or fallback


class YtDlpCollector(Collector):
    name = "ytdlp"

    def __init__(self, ytdlp: str = "yt-dlp", cookies: str | None = None, browser: str = "chrome"):
        self.ytdlp = ytdlp
        self.cookies = cookies
        self.browser = browser
        self.node = find_node()
        self._cookie_args = self._resolve_cookies()

    # —— 命令行拼装 ——

    def _base_args(self) -> list[str]:
        extra = []
        if self.node:
            extra += ["--js-runtimes", f"node:{self.node}"]
        return [self.ytdlp] + extra

    def _resolve_cookies(self) -> list[str]:
        if self.cookies:
            return ["--cookies", self.cookies]
        if _has_browser(self.browser):
            return ["--cookies-from-browser", self.browser]
        for b in ("edge", "brave", "chromium", "firefox", "safari"):
            if _has_browser(b):
                print(f"没找到 {self.browser} 的 cookie，改用 {b}", file=sys.stderr)
                return ["--cookies-from-browser", b]
        return []

    def _run(self, args: list[str], **kw) -> subprocess.CompletedProcess:
        cmd = [str(a) for a in self._base_args() + args]
        print("+", " ".join(cmd), file=sys.stderr)
        return subprocess.run(cmd, check=True, **kw)

    # —— Collector 协议 ——

    def matches(self, url: str) -> bool:
        return True  # 兜底：谁都不要的链接归它

    def discover(self, url: str, limit: int, favorites: bool = False) -> list[Ref]:
        raw = self._run(["--flat-playlist", "-J", "--no-warnings"] + self._cookie_args + [url],
                        capture_output=True, text=True).stdout
        dec = json.JSONDecoder()
        info, _ = dec.raw_decode(raw[raw.index("{"):])
        author = info.get("uploader") or info.get("channel") or info.get("title") or ""

        if info.get("_type") != "playlist":
            vid = slug(info.get("id"), "v" + str(abs(hash(url)) % 10**8))
            return [Ref(id=vid, url=info.get("webpage_url") or url,
                        title=info.get("title") or "", author=author)]

        refs = []
        for e in (info.get("entries") or [])[:limit]:
            vid = str(e.get("id") or "")
            if not vid:
                continue
            page = e.get("url") or e.get("webpage_url") or url
            if page and not str(page).startswith("http"):
                page = "https://www.youtube.com/watch?v=" + vid if "youtube" in url else url
            refs.append(Ref(id=slug(vid), url=page, title=e.get("title") or "", author=author))
        return refs

    def fetch(self, ref: Ref, workdir: Path) -> Post | None:
        workdir.mkdir(parents=True, exist_ok=True)
        vfile = workdir / "v.mp4"
        try:
            # 只取视频流，抽帧用不到音轨；按 1080p 封顶，避免动辄几百 MB 的 4K
            self._run(["-f", "bestvideo[height<=1080][ext=mp4]/bv*[height<=1080]/b",
                       "--no-playlist", "-o", vfile] + self._cookie_args + [ref.url])
        except subprocess.CalledProcessError as ex:
            print(f"下载失败 {ref.id}: {ex}", file=sys.stderr)
            return None
        files = sorted(workdir.glob("v*.mp4"))
        if not files:
            return None
        return Post(id=ref.id, author=ref.author, title=ref.title, platform="auto",
                    source_url=ref.url, files=[files[0]], video=True)

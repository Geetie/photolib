#!/usr/bin/env python3
"""抖音采集器（可选插件）。

抖音的 detail 接口要页面内同源 fetch + 签名，yt-dlp 直连会 403。所以这个插件用
tabbit-cli 驱动**你自己登录的浏览器**取直链，再用普通 HTTP 下载。

    可用条件   ~/.local/bin/tabbit-cli 存在（available() 里探测）
    单条作品   discover → 1 个 Ref
    作者主页   discover → 浏览器渲染列表后读出作品 id（yt-dlp 拿不到）
    我的收藏   discover(favorites=True) → 浏览器点开「收藏」标签后读 id
    fetch      图文帖下载原图（url_list 无水印）；视频下载直链，交给 ingest 抽帧

走的是用户自己的账号，所以有风控约束（不要在没问过用户的情况下放宽）：
单线程、一次最多 20 条、两条之间歇 8–15 秒、只读不写。

探测不到 tabbit-cli 时 available() 返回 False，注册表自动跳过它，
抖音链接会退回 yt-dlp（多半 403，但不会让整个程序崩）。
"""
from __future__ import annotations

import random
import sys
import time
from pathlib import Path

from PIL import Image

from .base import Collector, Post, Ref

TABBIT_CLI = Path.home() / ".local/bin/tabbit-cli"

#: 抖音任何一次运行最多请求的作品数（风控，不是技术限制）
DOUYIN_MAX = 20


class DouyinTabbitCollector(Collector):
    name = "douyin_tabbit"
    max_per_run = DOUYIN_MAX

    def __init__(self):
        self._mod = None

    # —— 可用性 ——

    def available(self) -> tuple[bool, str]:
        if not TABBIT_CLI.exists():
            return False, f"没找到 {TABBIT_CLI}（抖音需要 tabbit-cli 驱动已登录的浏览器）"
        try:
            self._bridge()
        except ImportError as ex:
            return False, f"抖音桥接模块不可用：{ex}"
        return True, ""

    def _bridge(self):
        """延迟导入：没装 tabbit 的机器上，ingest 不该因为 import 失败而崩。"""
        if self._mod is None:
            import douyin  # noqa: PLC0415  lib/scripts/douyin.py
            self._mod = douyin
        return self._mod

    # —— 路由 ——

    def matches(self, url: str) -> bool:
        return "douyin.com" in url

    def discover(self, url: str, limit: int, favorites: bool = False) -> list[Ref]:
        dy = self._bridge()
        is_home = "/user/" in url and "modal_id=" not in url
        is_fav = favorites or url.rstrip("/").split("/")[3:4] == ["favorites"]

        if is_fav:
            ls = dy.favorites("self", depth=limit)
            ids = ls["ids"][:limit]
        elif is_home:
            # 抖音主页 yt-dlp 拿不到列表：用浏览器的登录页把卡片渲染出来再读 id
            ls = dy.listing(url)
            ids = ls["ids"][:limit]
        else:
            ids = [dy.aweme_id(url)]
        return [Ref(id=v, url=f"https://www.douyin.com/video/{v}") for v in ids]

    # —— 下载 ——

    def fetch(self, ref: Ref, workdir: Path) -> Post | None:
        dy = self._bridge()
        try:
            d = dy.info(ref.id)
        except SystemExit as ex:
            # 一条拿不到不该拖垮整批：记下来继续，下次再跑这条
            print(f"  跳过 {ref.id}：{str(ex)[:160]}", file=sys.stderr)
            return None

        workdir.mkdir(parents=True, exist_ok=True)
        author = d.get("author") or ref.author
        title = d.get("desc") or ref.title

        if d.get("imgs"):
            files = []
            for i, u in enumerate(d["imgs"]):
                # 直链是 webp（可能带水印的 download_url_list 不用），转存成 jpg
                dest = workdir / f"n{i:02d}.jpg"
                dy.download(u, dest)
                Image.open(dest).convert("RGB").save(dest, quality=95)
                files.append(dest)
            im = Image.open(files[0])
            return Post(id=ref.id, author=author, title=title, platform="douyin",
                        source_url=ref.url, files=files, video=False,
                        width=im.width, height=im.height)

        v = d.get("video") or {}
        if not v.get("url"):
            print(f"  跳过 {ref.id}：没有视频地址", file=sys.stderr)
            return None
        vfile = workdir / "v.mp4"
        dy.download(v["url"], vfile)
        return Post(id=ref.id, author=author, title=title, platform="douyin",
                    source_url=ref.url, files=[vfile], video=True,
                    width=v.get("w") or 0, height=v.get("h") or 0,
                    duration=v.get("dur") or 0.0)

    def pause(self) -> None:
        time.sleep(8 + random.random() * 7)

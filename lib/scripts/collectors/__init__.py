#!/usr/bin/env python3
"""采集器注册表：按链接挑一个能用的采集器。

    from collectors import resolve
    col = resolve(url)          # 抖音链接优先给 douyin_tabbit，不可用就退回 ytdlp
    refs = col.discover(url, limit)
    post = col.fetch(refs[0], workdir)

内置两个（见 base.py 顶部的说明），第三方通过 entry point 加进来：

    [project.entry-points."photolib.collectors"]
    mysite = "mypkg.collector:MyCollector"

挑选规则：
1. 按顺序问每个采集器 matches(url)，且 available() 为真 → 用它；
2. 有插件认这个链接但不可用 → 打印原因，继续问下一个（ytdlp 的 matches 恒为
   True，所以最后一定会落到它，不会让整条命令失败）；
3. 一个都没有 → 报错退出。
"""
from __future__ import annotations

import sys
from importlib.metadata import entry_points

from .base import Collector, Post, Ref
from .douyin_tabbit import DouyinTabbitCollector
from .ytdlp import YtDlpCollector

ENTRY_POINT_GROUP = "photolib.collectors"

__all__ = ["Collector", "Post", "Ref", "resolve", "all_collectors"]


def _load_third_party() -> list[Collector]:
    """读 entry point 装的第三方采集器。装了但导入失败只警告，不影响内置的。"""
    out = []
    try:
        eps = entry_points(group=ENTRY_POINT_GROUP)
    except TypeError:  # 老版本 importlib.metadata 的签名不同
        eps = entry_points().get(ENTRY_POINT_GROUP, [])
    for ep in eps:
        try:
            obj = ep.load()
            out.append(obj() if isinstance(obj, type) else obj)
        except Exception as ex:  # noqa: BLE001  第三方插件坏了不该拖垮主流程
            print(f"采集器插件 {ep.name} 加载失败：{ex}", file=sys.stderr)
    return out


def all_collectors(ytdlp: str = "yt-dlp", cookies: str | None = None,
                   browser: str = "chrome") -> list[Collector]:
    """全部采集器：内置 + 第三方。顺序即优先级（越靠前越先用）。"""
    return [DouyinTabbitCollector(), *_load_third_party(),
            YtDlpCollector(ytdlp=ytdlp, cookies=cookies, browser=browser)]


def resolve(url: str, ytdlp: str = "yt-dlp", cookies: str | None = None,
            browser: str = "chrome") -> Collector:
    """挑一个能处理这个链接的采集器。永远返回一个（最差是 ytdlp）。"""
    cols = all_collectors(ytdlp=ytdlp, cookies=cookies, browser=browser)
    blocked = []
    for c in cols:
        if not c.matches(url):
            continue
        ok, why = c.available()
        if ok:
            if blocked:
                print(f"退回 {c.name}（可能拿不到媒体）", file=sys.stderr)
            return c
        blocked.append((c.name, why))
    for name, why in blocked:
        print(f"采集器 {name} 认得这个链接但不可用：{why}", file=sys.stderr)
    raise SystemExit("没有可用的采集器")

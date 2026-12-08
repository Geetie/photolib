#!/usr/bin/env python3
"""采集器协议：把「一个链接」变成「磁盘上的媒体文件」。

采集器只管**取回来**，不管好不好看：
    discover(url) → 这个链接背后有哪些作品要抓（单条 / 作者主页 / 我的收藏）
    fetch(ref)    → 把其中一个作品下载到 workdir，返回元数据
筛帧、打分、入库全在 ingest.py，采集器不碰——所以加一个平台只要实现这两个方法。

第三方采集器通过 entry point 注册，无需改本仓库：

    # pyproject.toml
    [project.entry-points."photolib.collectors"]
    mysite = "mypkg.collector:MyCollector"

内置的两个：
    ytdlp          通用（YouTube / X / Instagram / 小红书 …），永远可用，作兜底
    douyin_tabbit  抖音专用，需要 tabbit-cli + 登录态；探测不到就自动禁用
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Ref:
    """一个待抓的作品引用。discover() 的产物，fetch() 的输入。"""

    id: str                      # 作品 id，同时是 photos/<id>/ 目录名
    url: str                     # 作品页链接（写进 items.json 的 source_url）
    title: str = ""
    author: str = ""


@dataclass
class Post:
    """fetch() 的产物：媒体已经落在磁盘上，元数据齐全。"""

    id: str
    author: str
    title: str
    platform: str
    source_url: str
    files: list[Path] = field(default_factory=list)  # 视频 1 个，或图片 N 个
    video: bool = False          # True=files 里是视频，要抽帧；False=图片直接筛
    width: int = 0
    height: int = 0
    duration: float = 0.0


class Collector:
    """采集器基类。子类至少实现 available / matches / discover / fetch。"""

    name = "base"
    #: 一次运行最多抓多少条（0 = 不限）。风控敏感的平台设上限。
    max_per_run = 0

    def available(self) -> tuple[bool, str]:
        """(能不能用, 不能用的原因)。不能用时注册表会跳过它并告诉用户原因。"""
        return True, ""

    def matches(self, url: str) -> bool:
        """这个链接归不归我管。"""
        raise NotImplementedError

    def discover(self, url: str, limit: int, favorites: bool = False) -> list[Ref]:
        """列出这个链接背后要抓的作品。单条作品返回 1 个，作者主页/收藏返回多个。"""
        raise NotImplementedError

    def fetch(self, ref: Ref, workdir: Path) -> Post | None:
        """下载一个作品到 workdir。返回 None 表示这个作品没有可用媒体（调用方跳过）。"""
        raise NotImplementedError

    def pause(self) -> None:
        """两条作品之间歇多久。风控敏感的平台在这里 sleep。"""
        return None

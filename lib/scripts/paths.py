#!/usr/bin/env python3
"""统一路径解析：把「代码资产」和「个人数据」分开。

代码资产（进公开仓库）：
    lib/                     画廊静态页、脚本
    lib/data/schema.json     标签词表
    lib/models/              模型权重（体积大，gitignore，靠 setup.sh 下载）
    lib/threshold_check/     回归基准图（gitignore，靠脚本下载，见 docs）

个人数据（永远不进公开仓库）：
    data/library/items.json  你的库
    data/library/photos/     抽出来的图
    data/library/downloads/  抓取临时文件
    data/library/archive/    purge 归档

优先级：环境变量 PHOTOLIB_DATA_DIR > data/library/ > lib/{data,photos}（旧布局，兼容）
旧布局下 items.json 在 lib/data/，新布局在 data/library/；两边都认，迁移脚本见 scripts/migrate_layout.py
"""
import os
from pathlib import Path

LIB = Path(__file__).resolve().parent.parent          # lib/
REPO = LIB.parent                                     # 项目根
MODELS = LIB / "models"
SCHEMA = LIB / "data" / "schema.json"                 # 词表是代码资产，留在 lib 里

# 标签体系等「代码资产」所在的 data 目录（triage.py 读 schema 用）
LIB_DATA = LIB / "data"


def _legacy() -> bool:
    """没有 data/library 但有 lib/data/items.json → 旧布局。"""
    return not (REPO / "data" / "library").exists() and (LIB / "data" / "items.json").exists()


def data_root() -> Path:
    """个人数据根目录。"""
    env = os.environ.get("PHOTOLIB_DATA_DIR")
    if env:
        return Path(env).expanduser().resolve()
    if _legacy():
        return LIB / "data"
    return REPO / "data" / "library"


def photos_root() -> Path:
    env = os.environ.get("PHOTOLIB_DATA_DIR")
    if env:
        return Path(env).expanduser().resolve() / "photos"
    if _legacy():
        return LIB / "photos"
    return REPO / "data" / "library" / "photos"


def items_path() -> Path:
    return data_root() / "items.json"


def schema_path() -> Path:
    return SCHEMA


def models_path() -> Path:
    env = os.environ.get("PHOTOLIB_MODELS_DIR")
    return Path(env).expanduser().resolve() if env else MODELS


def downloads_root() -> Path:
    return data_root() / "downloads"


def archive_root() -> Path:
    return data_root() / "archive"


def ensure_data_dirs() -> None:
    for p in (data_root(), photos_root(), downloads_root()):
        p.mkdir(parents=True, exist_ok=True)


def resolve_rel(rel: str) -> Path:
    """items.json 里 images/marks 的相对路径（形如 photos/<id>/f00.jpg）→ 绝对路径。

    基准是 photos_root() 的父目录，所以新旧布局都对得上：
      新布局 data/library/photos/...  旧布局 lib/photos/...
    """
    p = Path(rel)
    if p.is_absolute():
        return p
    return photos_root().parent / p


def rel_of(path: Path) -> str:
    """绝对路径 → items.json 里存的相对路径（POSIX 分隔，跨平台稳定）。"""
    return path.resolve().relative_to(photos_root().parent).as_posix()


def describe() -> str:
    layout = "旧布局 lib/{data,photos}" if _legacy() else "新布局 data/library"
    return (f"数据布局：{layout}\n"
            f"  items.json  {items_path()}\n"
            f"  photos/     {photos_root()}\n"
            f"  models/     {models_path()}")


if __name__ == "__main__":
    print(describe())

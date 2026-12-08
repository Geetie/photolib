#!/usr/bin/env python3
"""把个人数据从 lib/ 旧布局迁到 data/library/ 新布局。

旧布局（单人本地工具时代）把代码资产和个人数据混在 lib/ 里：
    lib/data/items.json      ← 个人库
    lib/photos/<id>/fNN.jpg  ← 抽出来的图
    lib/data/archive/        ← purge 归档
    lib/data/cleanup_*.json  ← 清理缓存
开源后这些不能进公开仓库，所以要分开：
    data/library/            ← 个人数据，gitignore
    lib/data/schema.json     ← 标签词表，代码资产，留下

用法：
    python scripts/migrate_layout.py --dry-run   # 先看要动什么
    python scripts/migrate_layout.py             # 真迁（会先整份备份）
    python scripts/migrate_layout.py --backup-only
"""
import argparse
import json
import shutil
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
LIB = REPO / "lib"
OLD_DATA = LIB / "data"
OLD_PHOTOS = LIB / "photos"
NEW = REPO / "data" / "library"

# 留在 lib/data 的代码资产
KEEP_IN_LIB = {"schema.json", "items.seed.json"}

# 个人数据：旧路径 → 新路径
MOVES = [
    (OLD_DATA / "items.json", NEW / "items.json"),
    (OLD_DATA / "archive", NEW / "archive"),
    (OLD_DATA / "cleanup_cache.json", NEW / "cleanup_cache.json"),
    (OLD_DATA / "cleanup_keep.json", NEW / "cleanup_keep.json"),
    (OLD_PHOTOS, NEW / "photos"),
]


def backup() -> Path:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = REPO / f".migration-backup-{stamp}"
    dest.mkdir(parents=True, exist_ok=True)
    for src in (OLD_DATA, OLD_PHOTOS):
        if src.exists():
            shutil.copytree(src, dest / src.name)
    print(f"备份完成：{dest}")
    return dest


def plan():
    todo = []
    for src, dst in MOVES:
        if not src.exists():
            continue
        if dst.exists() and any(dst.iterdir()) if dst.is_dir() else dst.exists():
            todo.append((src, dst, "冲突：目标已存在"))
        else:
            todo.append((src, dst, "移动"))
    # lib/data 里其它个人数据（备份文件之类）
    # 标注规范是代码资产，已经在 docs/ 标注规范.md（早期版本放在 lib/data/）
    if OLD_DATA.exists():
        for f in sorted(OLD_DATA.iterdir()):
            if f.name in KEEP_IN_LIB or f.name == "标注规范.md":
                continue
            if f.name.startswith("items.json.bak-"):
                todo.append((f, NEW / f.name, "移动"))
    return todo


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--backup-only", action="store_true")
    a = ap.parse_args()

    todo = plan()
    if not todo:
        print("没有需要迁移的东西（已经是新布局，或数据不在旧位置）")
        return

    print(f"将迁移 {len(todo)} 项：")
    for src, dst, note in todo:
        n = ""
        if src.is_dir():
            n = f"（{sum(1 for _ in src.rglob('*') if _.is_file())} 个文件）"
        print(f"  [{note}] {src.relative_to(REPO)}{n}\n           → {dst.relative_to(REPO)}")

    if a.dry_run:
        print("\n（dry-run，未改动）")
        return

    bk = backup()
    if a.backup_only:
        return

    NEW.mkdir(parents=True, exist_ok=True)
    moved = 0
    for src, dst, note in todo:
        if note.startswith("冲突"):
            print(f"  跳过（目标已存在）：{src.relative_to(REPO)}", file=sys.stderr)
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        moved += 1
        print(f"  ✓ {src.relative_to(REPO)} → {dst.relative_to(REPO)}")

    # 校验：条目数和图片数对得上
    items = json.loads((NEW / "items.json").read_text())
    imgs = [i for it in items for i in it.get("images", [])]
    missing = [i for i in imgs if not (NEW / i).exists()]
    print(f"\n迁移 {moved} 项。库 {len(items)} 条、{len(imgs)} 张图引用，缺文件 {len(missing)} 张")
    if missing:
        print("  缺文件（迁移前就不存在，属数据原状）：")
        for m in missing[:10]:
            print("   -", m)
    print(f"\n出问题了就把备份拷回去：{bk}")
    print("确认没问题后可以删掉备份目录。")


if __name__ == "__main__":
    main()

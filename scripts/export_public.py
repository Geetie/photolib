#!/usr/bin/env python3
"""从私有仓库导出「可以公开」的干净树。

    .venv/bin/python -I scripts/export_public.py /tmp/photolib-public
    .venv/bin/python -I scripts/export_public.py /tmp/photolib-public --verify-only

**为什么不能直接 `git push` 到公开仓库**：私有仓库的 git 历史里有 319 张版权图片
（`lib/pq_check/` 217 张是从别人 YouTube 视频截的，`lib/threshold_check/` 102 张来自
Unsplash 图源且许可不允许批量分发）外加整个个人图库。`.gitignore` 只挡**未跟踪**的文件，
**已经跟踪的文件不受影响**，所以 `git ls-files` 里它们还在。

所以公开仓库走「白名单导出」而不是「推分支」：
  - 只导出下面 ALLOW 列出的路径，其余一律不带；
  - 导出后逐项校验，发现媒体文件 / 个人数据 / 本机绝对路径就**拒绝**（退出码 1）；
  - 目标目录会被清空重建，不要指到有东西的地方。

导出的树是一个**全新的 git 仓库**（没有历史），所以公开仓库看不到任何历史提交里的图。
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

#: 根目录文件白名单
ROOT_FILES = [
    ".gitignore", ".env.example", "CLAUDE.md", "CONTRIBUTING.md", "DESIGN.md",
    "LICENSE", "README.md", "pyproject.toml", "add.sh", "open.sh", "使用说明.md",
]

#: 目录白名单（整棵子树带，但会被 FORBIDDEN 规则再筛一遍）
ALLOW_DIRS = [
    ".claude",
    "docs",
    "lib/scripts",
    "lib/data",
    "scripts",
    "tests",
]

#: 白名单目录里额外允许的单文件
ALLOW_FILES = [
    "lib/index.html",
    "lib/manage.html",
    "lib/config.example.json",
]

#: 即使在白名单目录里也不许带的东西
FORBIDDEN_SUFFIX = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".mp4", ".mov",
                    ".mkv", ".webm", ".pth", ".safetensors", ".pt", ".onnx", ".zip"}
FORBIDDEN_PARTS = {"__pycache__", ".DS_Store", ".pytest_cache", ".ruff_cache",
                   "pq_check", "threshold_check", "synth_check", "models",
                   "photos", "downloads", "archive", "node_modules",
                   # docs/screenshots/ 现在放的是**真实图库**的截图（别人的照片），
                   # 属于个人数据 + 版权内容。要放演示截图必须来自 CC0 演示库。
                   "screenshots"}
#: 个人数据 / 本机配置 / 凭证文件名
FORBIDDEN_NAMES = {"items.json", "cleanup_cache.json", "cleanup_keep.json",
                   "config.json", ".env", "cookies.txt"}
#: 构建产物：直接跳过，不算「问题」（它们本来就不该被导出）
SKIP_PARTS = {"__pycache__", ".pytest_cache", ".ruff_cache", "node_modules"}

#: 不许出现在公开内容里的字符串
LEAK_PATTERNS = [
    (re.compile(r"/Users/[A-Za-z0-9_.-]+/"), "本机绝对路径"),
    (re.compile(r"/home/[A-Za-z0-9_.-]+/"), "本机绝对路径"),
    (re.compile(r"sk-[A-Za-z0-9]{16,}"), "疑似 API key"),
    # 只查 cookie 键名：文档里提到「cookies.txt」这个文件名是正常的，
    # 真有凭证文件会被 FORBIDDEN_NAMES 挡住
    (re.compile(r"sessionid|sid_guard", re.I), "疑似登录凭证"),
    # 抖音/小红书作品 id 是 15–19 位数字：文档或测试里出现它，等于泄露了收藏了什么
    (re.compile(r"\b\d{15,}\b"), "疑似真实作品 id"),
]

#: 扫描器自己包含这些模式字面量，跳过以免自我匹配
SELF = "scripts/export_public.py"


def is_forbidden(rel: Path) -> str | None:
    if rel.suffix.lower() in FORBIDDEN_SUFFIX:
        return f"媒体/权重文件（{rel.suffix}）"
    for part in rel.parts:
        if part in FORBIDDEN_PARTS:
            return f"禁止的目录（{part}）"
    if rel.name in FORBIDDEN_NAMES:
        return f"个人数据/本机配置（{rel.name}）"
    return None


def collect() -> tuple[list[Path], list[tuple[Path, str]], list[str]]:
    """返回 (要导出的, 自动排除的, 显式白名单里却违规的)。

    白名单目录里命中 FORBIDDEN 的文件（基准图集、真实图库截图）是**预期内**的，
    自动排除并记一笔，不算错误；只有显式点名的文件违规才算配置错误。
    """
    out: list[Path] = []
    excluded: list[tuple[Path, str]] = []
    explicit_bad: list[str] = []

    for name in [*ROOT_FILES, *ALLOW_FILES]:
        p = ROOT / name
        if not p.is_file():
            print(f"  （跳过不存在的 {name}）", file=sys.stderr)
            continue
        rel = p.relative_to(ROOT)
        why = is_forbidden(rel)
        if why:
            explicit_bad.append(f"{rel} —— 显式白名单里的文件却违规：{why}")
        else:
            out.append(rel)

    for d in ALLOW_DIRS:
        base = ROOT / d
        if not base.is_dir():
            print(f"  （跳过不存在的目录 {d}）", file=sys.stderr)
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(ROOT)
            if any(part in SKIP_PARTS for part in rel.parts):
                continue
            why = is_forbidden(rel)
            if why:
                excluded.append((rel, why))
            else:
                out.append(rel)
    return out, excluded, explicit_bad


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dest", help="导出目标目录（会被清空重建）")
    ap.add_argument("--verify-only", action="store_true", help="只校验不导出")
    a = ap.parse_args()

    files, excluded, problems = collect()

    if not a.verify_only:
        dest = Path(a.dest).expanduser().resolve()
        if dest == ROOT or ROOT in dest.parents:
            raise SystemExit("目标目录不能在仓库内部")
        if dest.exists():
            shutil.rmtree(dest)
        dest.mkdir(parents=True)
        for rel in files:
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel, dest / rel)
        print(f"已导出 {len(files)} 个文件 → {dest}")

    # —— 泄漏扫描：只看文本文件 ——
    scan_root = ROOT if a.verify_only else Path(a.dest).expanduser().resolve()
    for rel in files:
        if is_forbidden(rel) or str(rel) == SELF:
            continue
        p = scan_root / rel
        if not p.is_file() or p.suffix.lower() not in {".py", ".md", ".json", ".html",
                                                     ".sh", ".toml", ".yml", ".yaml", ".txt"}:
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for pat, why in LEAK_PATTERNS:
            m = pat.search(text)
            if m:
                problems.append(f"{rel} —— {why}：{m.group(0)[:60]}")

    if excluded:
        print(f"\n自动排除 {len(excluded)} 个不能公开的文件：")
        for rel, why in excluded:
            print(f"  {rel} —— {why}")

    if problems:
        print(f"\n❌ 发现 {len(problems)} 个不能公开的东西：", file=sys.stderr)
        for p in problems[:40]:
            print(f"  {p}", file=sys.stderr)
        if len(problems) > 40:
            print(f"  …… 还有 {len(problems) - 40} 个", file=sys.stderr)
        return 1

    print(f"\n✅ 校验通过：导出 {len(files)} 个文件，无媒体、无个人数据、无本机路径、无凭证")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

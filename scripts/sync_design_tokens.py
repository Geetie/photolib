#!/usr/bin/env python3
"""把 DESIGN.md 的 token 同步进页面，消灭「手抄规范值」的漂移。

    .venv/bin/python -I scripts/sync_design_tokens.py           # 写入 lib/index.html
    .venv/bin/python -I scripts/sync_design_tokens.py --check   # 只检查，不写；漂移则退出码 1
    .venv/bin/python -I scripts/sync_design_tokens.py --print   # 只打印生成的 CSS

原理：`npx @google/design.md export --format css-tailwind DESIGN.md` 导出官方 CSS 变量，
再转成页面 `:root` 里用的 `--c-* / --t-* / --s-* / --r-*` 命名，写进 index.html 里
由 `/* DESIGN-TOKENS:BEGIN */` 和 `/* DESIGN-TOKENS:END */` 包住的区块。

改设计只改 DESIGN.md，然后跑一次这个脚本。**不要直接改 index.html 里的 token 区块**——
下次同步会被覆盖。区块之外的 CSS 随便改。
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DESIGN = ROOT / "DESIGN.md"
PAGE = ROOT / "lib" / "index.html"
BEGIN = "/* DESIGN-TOKENS:BEGIN */"
END = "/* DESIGN-TOKENS:END */"

#: export 出来的变量名 → 页面里用的名字
PREFIX = {"color": "c", "text": "t", "spacing": "s", "radius": "r",
          "tracking": "ls", "leading": "lh", "font-weight": "fw", "font": "f"}

#: 正则必须锚定已知前缀：贪婪的 `[a-z-]+` 会把 `--color-border-strong` 拆成
#: `color-border` + `strong`，而 `color-border` 不在映射表里，token 就被悄悄丢掉
KINDS = "|".join(sorted(PREFIX, key=len, reverse=True))
VAR_RE = re.compile(rf"--({KINDS})-([\w-]+):\s*([^;]+);")

#: 页面里是「字体栈」而不是单一字体名：export 会把 fontFamily 整串塞进 --font-*，
#: 页面已经用 --f-serif / --f-sans / --f-mono 三个变量，这里只做映射，不重复定义
FONT_ALIAS = {
    "Georgia": "serif", "-apple-system": "sans", "ui-monospace": "mono",
}


def export_css() -> str:
    r = subprocess.run(["npx", "--yes", "@google/design.md", "export",
                        "--format", "css-tailwind", str(DESIGN)],
                       capture_output=True, text=True, cwd=str(ROOT), timeout=300)
    if r.returncode != 0:
        raise SystemExit(f"design.md export 失败：\n{r.stderr[-800:]}")
    return r.stdout


def front_matter() -> dict:
    """读 DESIGN.md 的 YAML front matter（line-height 只在这里，官方 export 不输出）。"""
    import yaml
    src = DESIGN.read_text()
    if not src.startswith("---"):
        raise SystemExit("DESIGN.md 开头不是 YAML front matter")
    return yaml.safe_load(src.split("---", 2)[1]) or {}


def line_heights() -> list[tuple[str, str]]:
    out = []
    for name, t in (front_matter().get("typography") or {}).items():
        if isinstance(t, dict) and "lineHeight" in t:
            out.append((f"--lh-{name}", str(t["lineHeight"])))
    return sorted(out)


def to_page_vars(css: str) -> list[tuple[str, str]]:
    """`--color-primary: #ece8df;` → `("--c-primary", "#ece8df")`，按名字排序保持稳定。"""
    out = []
    for kind, name, val in VAR_RE.findall(css):
        kind = PREFIX[kind]
        val = val.strip()
        if kind == "f":
            # export 出来是带引号且转义的整串：'"Georgia, \"Songti SC\", serif"'
            bare = val.strip('"').replace('\\"', '"')
            key = next((v for k, v in FONT_ALIAS.items() if bare.startswith(k)), None)
            if not key:
                continue
            out.append((f"--f-{key}", bare))
            continue
        out.append((f"--{kind}-{name}", val))
    # 官方 css-tailwind 导出器不输出 lineHeight，从 front matter 补
    out += line_heights()
    return sorted(set(out))


def render(vars_: list[tuple[str, str]]) -> str:
    lines = [BEGIN, "    /* 由 scripts/sync_design_tokens.py 从 DESIGN.md 生成，请勿手改 */"]
    groups: dict[str, list[tuple[str, str]]] = {}
    for k, v in vars_:
        # 变量名以 `--` 开头，split("-") 前两项都是空串，类别在第 3 项
        groups.setdefault(k.lstrip("-").split("-")[0], []).append((k, v))
    for g in ("c", "f", "t", "lh", "ls", "fw", "s", "r"):
        if g not in groups:
            continue
        lines.append(f"    /* {g} */")
        for k, v in groups[g]:
            lines.append(f"    {k}:{v};")
    lines.append("    " + END)
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="只检查漂移，不写")
    ap.add_argument("--print", action="store_true", help="只打印生成的 CSS")
    a = ap.parse_args()

    block = render(to_page_vars(export_css()))
    if a.print:
        print(block)
        return 0

    src = PAGE.read_text()
    if BEGIN not in src or END not in src:
        raise SystemExit(f"{PAGE} 里找不到 {BEGIN} / {END} 标记")

    cur = re.search(re.escape(BEGIN) + r".*?" + re.escape(END), src, re.S).group(0)
    if cur == block:
        print("token 已同步，无需改动")
        return 0
    if a.check:
        print("⚠️ index.html 的 token 与 DESIGN.md 不一致，跑一次本脚本（不带 --check）同步", file=sys.stderr)
        return 1

    PAGE.write_text(src.replace(cur, block))
    print(f"已同步 {len(to_page_vars(export_css()))} 个 token → {PAGE.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

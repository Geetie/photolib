#!/usr/bin/env python3
"""`photolib` 命令行入口：把散在 lib/scripts/ 里的脚本收成一个命令。

    photolib ingest <链接> [--frames 8] [--limit 10] [--favorites]
    photolib triage pending|show|apply|purge
    photolib purge --dry-run
    photolib serve                      # 本地画廊 + 管理页（127.0.0.1:8777）
    photolib paths                      # 打印当前数据布局
    photolib collectors                 # 列出采集器及可用性

不装包也能用：`./add.sh`、`./open.sh` 和 `python lib/scripts/<脚本>.py` 都照旧。
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

USAGE = __doc__.strip().split("\n\n")[0]


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(USAGE)
        return 0
    cmd, rest = argv[0], argv[1:]

    if cmd == "collectors":
        from collectors import all_collectors
        for c in all_collectors():
            ok, why = c.available()
            cap = f"（每次最多 {c.max_per_run} 条）" if c.max_per_run else ""
            print(f"{'✓' if ok else '✗'} {c.name}{cap}" + (f" — {why}" if not ok else ""))
        return 0

    if cmd == "paths":
        import paths
        print(paths.describe())
        return 0

    # 其余子命令就是直接跑对应脚本，参数原样透传
    script = {"ingest": "ingest.py", "triage": "triage.py", "purge": "purge.py",
              "serve": "server.py"}.get(cmd)
    if script is None:
        print(f"未知子命令：{cmd}\n\n{USAGE}", file=sys.stderr)
        return 2
    import runpy
    sys.argv = [str(HERE / script), *rest]
    runpy.run_path(str(HERE / script), run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

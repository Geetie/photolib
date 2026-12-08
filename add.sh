#!/bin/sh
# 用法：
#   ./add.sh <链接或账号主页>        自动判断：主页→批量抓新作品；单个视频→抽帧
#   ./add.sh <链接> --frames 8      每个视频最多保留几个画面（默认 12，最多 40）
#   ./add.sh <链接> --limit 10      作者主页最多抓几条（默认 20）
#   ./add.sh <链接> --cookies 文件  抖音需要登录时用导出的 cookie 文件
#   ./add.sh --reanalyze            只重算已有图片的分析数值
#
# 其余参数原样传给 lib/scripts/ingest.py（见 --help）。
cd "$(dirname "$0")" || exit 1
if [ -x .venv/bin/python ]; then PY=.venv/bin/python; else PY=python3; fi
exec "$PY" -I lib/scripts/ingest.py "$@"

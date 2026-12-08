#!/bin/sh
# 在浏览器里打开摄影图鉴（自动起本地服务器，重复运行会复用）
# 服务器同时提供管理工作台（manage.html）的本地 API
cd "$(dirname "$0")/lib" || exit 1
PY=../.venv/bin/python
if ! curl -s -o /dev/null http://127.0.0.1:8777/index.html; then
  ("$PY" -I scripts/server.py >/tmp/photoshot-http.log 2>&1 &)
  sleep 1
fi
open "http://127.0.0.1:8777/index.html"

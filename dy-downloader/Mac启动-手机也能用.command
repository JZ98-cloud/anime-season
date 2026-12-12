#!/bin/bash
# 双击运行。第一次如果提示「无法打开」，请在这个文件上点右键，选「打开」。
cd "$(dirname "$0")" || exit 1
if command -v python3 >/dev/null 2>&1; then
  python3 app.py --lan "$@"
else
  echo "没有找到 Python 3。请先到 https://www.python.org/downloads/ 下载安装，装好后再双击这个文件。"
  read -r -p "按回车关闭…"
fi

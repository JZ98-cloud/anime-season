@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY=python"
where py >nul 2>nul && set "PY=py -3"
%PY% app.py --lan %*
if errorlevel 1 (
  echo.
  echo 没能启动。如果上面提示找不到 Python，请先到 https://www.python.org/downloads/ 下载安装，
  echo 安装时勾选 "Add python.exe to PATH"，装好后再双击这个文件。
  echo.
  pause
)

@echo off
setlocal
chcp 65001 >nul
set "GROK_PY=py -3"
%GROK_PY% -B -c "import sys, tkinter, tomllib, sqlite3; sys.exit(sys.version_info < (3, 11))" >nul 2>&1
if not errorlevel 1 goto run
set "GROK_PY=python"
%GROK_PY% -B -c "import sys, tkinter, tomllib, sqlite3; sys.exit(sys.version_info < (3, 11))" >nul 2>&1
if not errorlevel 1 goto run
echo 请安装 Python 3.11 或更新版本，包含 Tkinter 和 SQLite，并启用 Python Launcher 或添加到 PATH。
echo https://www.python.org/downloads/windows/
pause
exit /b 1

:run
%GROK_PY% -B -X utf8 "%~dp0start_grok.py" %*
if not errorlevel 1 exit /b 0
pause
exit /b 1

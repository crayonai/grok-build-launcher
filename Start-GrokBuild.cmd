@echo off
setlocal
python -B -X utf8 "%~dp0start_grok.py" %*
if errorlevel 1 (
    pause
    exit /b 1
)

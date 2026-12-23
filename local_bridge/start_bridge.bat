@echo off
title Speed Shorts Local Bridge (0-Cookie)
cd /d "%~dp0"
if not exist ".venv" (
    echo Creating Python virtual environment...
    python -m venv .venv
    .venv\Scripts\pip install --upgrade pip
    .venv\Scripts\pip install -r requirements.txt
)
echo Starting Speed Shorts Local Bridge on http://127.0.0.1:8787 ...
.venv\Scripts\python bridge_server.py
pause

@echo off
setlocal
chcp 65001 >nul
python -B -X utf8 "%~dp0app\watch_saves.py" --open --once
if errorlevel 1 pause

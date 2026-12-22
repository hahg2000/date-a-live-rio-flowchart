@echo off
setlocal
chcp 65001 >nul
python -B -X utf8 "%~dp0watch_saves.py" --open
if errorlevel 1 pause

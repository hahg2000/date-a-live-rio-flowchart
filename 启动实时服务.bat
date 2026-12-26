@echo off
setlocal
chcp 65001 >nul
python -B -X utf8 "%~dp0app\live_server.py"
if errorlevel 1 pause

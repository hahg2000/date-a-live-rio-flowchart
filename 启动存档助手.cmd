@echo off
setlocal
chcp 65001 >nul
python -B -X utf8 "%~dp0app\save_assistant.py"
if errorlevel 1 pause

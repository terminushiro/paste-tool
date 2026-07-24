@echo off
cd /d "%~dp0"
python paste_tray.py
if errorlevel 1 pause

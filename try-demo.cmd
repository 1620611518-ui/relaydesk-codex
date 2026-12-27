@echo off
setlocal
cd /d "%~dp0"
python -B -X utf8 demo.py
if errorlevel 1 echo Python 3.12 for Windows is recommended. See README.md.
pause

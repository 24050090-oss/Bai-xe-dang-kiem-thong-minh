@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === CK-HTTM: Web Thu Thap Du Lieu Train AI (http://localhost:8000) ===
python web_thu_thap.py %*
pause

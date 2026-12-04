@echo off
chcp 65001 >nul
cd /d "%~dp0server"
where python >nul 2>nul || (echo [ERROR] Python 3.11+ not found in PATH. & pause & exit /b 1)
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --port 8000
pause

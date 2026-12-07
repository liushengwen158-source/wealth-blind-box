@echo off
chcp 65001 >nul
cd /d "%~dp0web"
where npm.cmd >nul 2>nul || (echo [ERROR] Node.js LTS not found in PATH. & pause & exit /b 1)
npm.cmd install
npm.cmd run dev
pause

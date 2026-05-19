@echo off
echo ============================================
echo   Rule Flow Editor - Starting...
echo ============================================
echo.
echo [1/2] Starting Python bridge (port 8520)...
start "RuleFlow-Bridge" /d "%~dp0python-bridge" python api_server.py

echo [2/2] Starting frontend dev server...
cd /d "%~dp0"
npm run dev

pause

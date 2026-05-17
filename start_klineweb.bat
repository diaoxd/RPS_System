@echo off
chcp 65001 >nul

echo ============================================
echo   KlineWeb 系统启动中...
echo ============================================
echo.

REM ── 1. Flask API 服务 (端口 5001) ──
echo [1/2] 启动 Flask 数据 API (端口 5001)...
start "KlineWeb-Flask-API" cmd /c "cd /d c:\tool\RPS市场分析系统 && python web_app.py"

REM ── 2. 静态文件服务 (端口 8080) ──
echo [2/2] 启动静态文件服务 (端口 8080)...
start "KlineWeb-Static" cmd /c "cd /d c:\tool\RPS市场分析系统\回测\display\kline-web && python -m http.server 8080"

echo.
echo ============================================
echo   KlineWeb 已启动！
echo ============================================
echo.
echo   前端页面: http://127.0.0.1:8080
echo   数据 API: http://127.0.0.1:5001
echo   健康检查: http://127.0.0.1:5001/health
echo.
echo   关闭窗口不影响服务运行
echo   关闭方法: 关掉弹出来的两个命令行窗口
echo ============================================
echo.
pause

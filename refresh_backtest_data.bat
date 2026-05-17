@echo off
chcp 65001 >nul
cd /d c:\tool\RPS市场分析系统

echo ============================================
echo   回测数据 → KlineWeb 一键更新
echo ============================================
echo.

REM 运行导出脚本（自动匹配最新回测Excel）
python bt_framework/examples/export_backtest_for_kline.py %*

if %errorlevel% neq 0 (
    echo.
    echo [失败] 导出出错，请检查回测Excel是否存在
    pause
    exit /b %errorlevel%
)

echo.
echo [完成] backtest-trades.js 已更新
echo [完成] backtest-trades.json 已更新
echo.
echo ────────────────────────────────────────────
echo  下一步操作：
echo   1. 打开 http://127.0.0.1:8080
echo   2. Ctrl+Shift+R 硬刷新页面
echo   3. 点"回测"按钮查看最新交易标记
echo ────────────────────────────────────────────
echo.

pause

# -*- coding: utf-8 -*-
"""KLine-Web 一键启动：导出最新回测 → 刷新缓存 → 启动服务"""
import glob
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))


def find_latest_excel():
    pattern = os.path.join(ROOT, "reports", "回测交易记录_*.xlsx")
    files = glob.glob(pattern)
    if not files:
        return None
    return max(files, key=os.path.getmtime)


def main():
    print("=" * 44)
    print("  KLine-Web Launcher")
    print("=" * 44)
    print()

    # 1. 导出最新回测
    print("[1/2] Exporting latest backtest data...")
    latest = find_latest_excel()
    if latest:
        print(f"  File: {os.path.basename(latest)}")
        export_script = os.path.join(ROOT, "bt_framework", "examples", "export_backtest_for_kline.py")
        ret = subprocess.run([sys.executable, export_script, latest], cwd=ROOT)
        if ret.returncode != 0:
            print("  [WARN] Export failed, using cached data")
    else:
        print("  [WARN] No backtest Excel found, using cached data")

    # 2. 启动服务
    print("[2/2] Starting servers...")
    print("  - KLine API (port 5001): background")
    api_proc = subprocess.Popen(
        [sys.executable, "web_app.py"], cwd=ROOT,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )

    kline_dir = os.path.join(ROOT, "回测", "display", "kline-web")
    print(f"  - Static files (port 8080): foreground")
    print()
    print("=" * 44)
    print("  Open: http://127.0.0.1:8080")
    print("  Press Ctrl+C to stop")
    print("=" * 44)
    print()

    try:
        subprocess.run([sys.executable, "-m", "http.server", "8080"], cwd=kline_dir)
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        api_proc.terminate()
        api_proc.wait()


if __name__ == "__main__":
    main()

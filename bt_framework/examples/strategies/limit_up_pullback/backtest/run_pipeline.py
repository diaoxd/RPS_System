# -*- coding: utf-8 -*-
"""
涨停回调买入模型 一键回测流水线：回测 → Excel → Redis → kline-web 缓存刷新

用法：
    cd c:/tool/RPS市场分析系统

    # v2 = 只跑 7.3
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/backtest/run_pipeline.py v2 7.3.1,7.3.2,7.3.3

    # v1 = 全信号
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/backtest/run_pipeline.py v1

    # 自定义版本 + 指定信号
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/backtest/run_pipeline.py v3 7.1,7.2
"""
import os
import subprocess
import sys

PROJECT = r"c:\tool\RPS市场分析系统"
BACKTEST = os.path.join(PROJECT, r"bt_framework\examples\strategies\limit_up_pullback\backtest")


def run(cmd, label):
    print(f"\n{'=' * 50}\n  [{label}] {cmd}\n{'=' * 50}", flush=True)
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    ret = subprocess.run([sys.executable, *cmd], cwd=PROJECT, env=env)
    if ret.returncode != 0:
        print(f"\n[流水线中断] {label} 失败 (exit {ret.returncode})", flush=True)
        sys.exit(ret.returncode)


def main():
    version = sys.argv[1] if len(sys.argv) > 1 else "v1"
    signals = sys.argv[2] if len(sys.argv) > 2 else None

    steps = [
        ("回测", "trade_sim.py", signals),
        ("Excel", "export_excel.py", None),
        ("Redis", "export_limit_pullback_to_redis.py", version),
        ("kline-web 缓存", "export_limit_pullback_for_kline.py", None),
    ]
    for name, script, arg in steps:
        cmd = [os.path.join(BACKTEST, script)]
        if arg:
            cmd.append(arg)
        run(cmd, name)

    print(f"\n{'=' * 50}")
    print(f"  流水线完成：{version}（信号={signals or '全部'}）")
    print("  回测 → Excel → Redis → kline-web 已全部刷新")
    print("  前端强刷 Ctrl+F5 查看（走 Redis）")
    print(f"{'=' * 50}")


if __name__ == "__main__":
    main()

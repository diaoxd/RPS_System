# -*- coding: utf-8 -*-
"""
实验：7.3.2 加「交叉价距 MA20 下限」筛选（交叉价 ≤ MA20×(1-margin)，剔除贴边追高）
对不同 margin 逐个回测基准，观察胜率/收益/信号数的权衡。
"""
import os
import re
import subprocess
import sys

import pandas as pd

BASE = r"c:\tool\RPS市场分析系统"
SIGNALS = os.path.join(BASE, r"bt_framework\examples\strategies\limit_up_pullback\signal\signals.pkl")
SIM = os.path.join(BASE, r"bt_framework\examples\strategies\limit_up_pullback\backtest\trade_sim.py")

orig = pd.read_pickle(SIGNALS)

margins = [0.0, 0.01, 0.02, 0.03, 0.05]
print(f"{'margin':>7} {'7.3.2信号':>8} {'交易':>5} {'收益率':>9} {'胜率':>13}")
for m in margins:
    s = orig.copy()
    if m > 0:
        is732 = s["signal"] == "7.3.2"
        # 剔除 7.3.2 中交叉价贴边 MA20（> MA20×(1-margin)）的行
        bad = is732 & (s["cross_price"] > s["ma20_at_cross"] * (1 - m))
        s = s[~bad]
    s.to_pickle(SIGNALS)
    r = subprocess.run(
        [sys.executable, SIM, "7.3.2", "100000", "1000000", "100", "none"],
        cwd=BASE, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    out = r.stdout + r.stderr
    n_sig = int((s["signal"] == "7.3.2").sum())
    m_ret = re.search(r"收益率 \+?([0-9.]+)%", out)
    m_win = re.search(r"胜率 ([0-9.]+)%（(\d+)/(\d+)）", out)
    m_trade = re.search(r"交易 (\d+) 笔", out)
    ret = m_ret.group(1) if m_ret else "?"
    win = f"{m_win.group(1)}%({m_win.group(2)}/{m_win.group(3)})" if m_win else "?"
    trade = m_trade.group(1) if m_trade else "?"
    print(f"{m:>6.0%} {n_sig:>8} {trade:>5} {ret:>9}% {win:>13}")

orig.to_pickle(SIGNALS)
print("已恢复原始 signals.pkl")

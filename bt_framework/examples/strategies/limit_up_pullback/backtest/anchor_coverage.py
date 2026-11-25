# -*- coding: utf-8 -*-
"""
锚点涨幅分档 × 7.3.2 信号覆盖率

口径：
  锚点涨幅 = 涨停日收盘价 / 涨停日前11交易日最低点 - 1
  覆盖率 = 该档命中 7.3.2 信号的候选数 / 该档候选总数
  （复用 signal_engine 的 detect_60min 检测逻辑，只统计 7.3.2）

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/backtest/anchor_coverage.py
"""
import os
import sys
import numpy as np
import pandas as pd

BASE = r"c:\tool\RPS市场分析系统\bt_framework"
CAND = os.path.join(BASE, r"examples\strategies\limit_up_pullback\select\candidates.pkl")
MIN60 = os.path.join(BASE, r"data\minute_60.pkl")
DAILY = os.path.join(BASE, r"data\stock_daily_enhanced.pkl")

sys.path.insert(0, os.path.join(BASE, r"examples\strategies\limit_up_pullback\signal"))
from signal_engine import detect_60min, _slice, WARMUP_DAYS, WIN_DAYS

BINS = [-np.inf, 0.30, 0.50, np.inf]
LABELS = ["≤30%", "30%~50%", ">50%"]


def main():
    cand = pd.read_pickle(CAND)
    daily = pd.read_pickle(DAILY)
    daily_map = {c: g for c, g in daily.groupby("code")}
    min60 = pd.read_pickle(MIN60)

    with open(os.path.join(BASE, r"data\bad_minute_codes.txt"), encoding="utf-8") as f:
        bad = {ln.strip() for ln in f if ln.strip()}

    rows = []
    for r in cand.itertuples():
        code = r.code
        if code in bad:
            continue
        dd = daily_map.get(code)
        if dd is None:
            continue
        dd = dd.reset_index(drop=True)
        pos = dd.index[dd["date"] == pd.Timestamp(r.limit_date)].tolist()
        if not pos:
            continue
        idx = pos[0]
        if idx < 1:
            continue
        lo11 = dd.iloc[max(0, idx - 11):idx]["Low"].min()
        close = dd["Close"].iloc[idx]
        if lo11 <= 0:
            continue
        anchor = close / lo11 - 1
        if idx + 1 >= len(dd):
            continue
        win_start = dd["date"].iloc[idx + 1]
        win_end = dd["date"].iloc[min(idx + WIN_DAYS, len(dd) - 1)]
        warmup_start = dd["date"].iloc[max(0, idx - WARMUP_DAYS)]
        hit72 = False
        if code in min60:
            sub, valid = _slice(min60[code], warmup_start, win_start, win_end)
            if len(sub):
                hits = detect_60min(sub, valid)
                hit72 = any(h[0] == "7.3.2" for h in hits)
        rows.append({"code": code, "anchor": anchor, "hit72": hit72})

    df = pd.DataFrame(rows)
    df["bin"] = pd.cut(df["anchor"], bins=BINS, labels=LABELS, right=True)
    print(f"去脏票后候选 {len(df)} 只\n")
    print(f"{'档位':<9s}{'候选':>6s}{'7.3.2命中':>9s}{'覆盖率':>8s}")
    for b in LABELS:
        sub = df[df["bin"] == b]
        n = len(sub)
        hit = int(sub["hit72"].sum())
        print(f"{b:<9s}{n:>6d}{hit:>9d}{hit/n:>8.1%}")
    print(f"{'合计':<9s}{len(df):>6d}{int(df['hit72'].sum()):>9d}{df['hit72'].mean():>8.1%}")


if __name__ == "__main__":
    main()

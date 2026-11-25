# -*- coding: utf-8 -*-
"""
锚点涨幅分档统计 —— 涨停日(锚点)相对前11日最低点涨幅 vs 胜率/收益率

口径：
  锚点 = 涨停日（断板日 limit_date）
  锚点涨幅 = 涨停日收盘价 / 涨停日前11交易日最低点 - 1
  分档 = ≤30% / 30%~50% / >50%

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/backtest/anchor_return_stats.py [信号1,信号2]
"""
import os
import sys

import numpy as np
import pandas as pd

BASE = r"c:\tool\RPS市场分析系统\bt_framework"
DAILY = os.path.join(BASE, r"data\stock_daily_enhanced.pkl")
CAND = os.path.join(BASE, r"examples\strategies\limit_up_pullback\select\candidates.pkl")
SIG = os.path.join(BASE, r"examples\strategies\limit_up_pullback\signal\signals.pkl")
TRADES = os.path.join(BASE, r"examples\strategies\limit_up_pullback\backtest\trades.pkl")

BINS = [-np.inf, 0.30, 0.50, np.inf]
LABELS = ["≤30%", "30%~50%", ">50%"]


def main():
    filter_signals = sys.argv[1].split(",") if len(sys.argv) > 1 else None

    # ① 日线 → 每股票 map
    daily = pd.read_pickle(DAILY)
    daily_map = {c: g.reset_index(drop=True) for c, g in daily.groupby("code")}
    del daily

    # ② candidates → 每候选锚点涨幅 (code, limit_date) → anchor_ret
    cand = pd.read_pickle(CAND)
    anchor_map = {}
    for r in cand.itertuples():
        d = daily_map.get(r.code)
        if d is None:
            continue
        pos = d.index[d["date"] == pd.Timestamp(r.limit_date)].tolist()
        if not pos:
            continue
        idx = pos[0]
        if idx < 1:
            continue
        lo11 = d.iloc[max(0, idx - 11):idx]["Low"].min()
        close = d["Close"].iloc[idx]
        if lo11 <= 0:
            continue
        anchor_map[(r.code, pd.Timestamp(r.limit_date))] = close / lo11 - 1
    print(f"候选 {len(cand)}，算得锚点涨幅 {len(anchor_map)} 条")

    # ③ signals → (code, signal) → [(signal_time, limit_date)]
    sig = pd.read_pickle(SIG)
    sig = sig[sig["level"] != "5分钟(做T)"].reset_index(drop=True)
    sig["signal_time"] = pd.to_datetime(sig["signal_time"])
    sig["limit_date"] = pd.to_datetime(sig["limit_date"])
    sig_groups = {}
    for r in sig.itertuples():
        sig_groups.setdefault((r.code, r.signal), []).append((r.signal_time, r.limit_date))

    # ④ trades → 关联锚点涨幅
    td = pd.read_pickle(TRADES)
    td["buy_time"] = pd.to_datetime(td["buy_time"])

    def resolve_anchor(row):
        lst = sig_groups.get((row["code"], row["signal"]), [])
        buy = row["buy_time"]
        best = None
        for st, ld in lst:
            if st < buy and (best is None or st > best[0]):
                best = (st, ld)
        if best is None:
            return np.nan
        return anchor_map.get((row["code"], pd.Timestamp(best[1])), np.nan)

    td["anchor_ret"] = td.apply(resolve_anchor, axis=1)
    matched = td["anchor_ret"].notna().sum()
    print(f"交易 {len(td)} 笔，关联到锚点涨幅 {matched} 笔")

    if filter_signals:
        td = td[td["signal"].isin(filter_signals)].reset_index(drop=True)

    # ⑤ 分档统计
    td["anchor_bin"] = pd.cut(td["anchor_ret"], bins=BINS, labels=LABELS, right=True)
    print(f"\n{'='*72}")
    print(f"锚点涨幅分档统计（信号: {filter_signals or '全部'}）")
    print(f"{'='*72}")
    for sig_name, grp in td.groupby("signal"):
        print(f"\n【{sig_name}】")
        print(f"  {'档位':<9s}{'笔数':>5s}  {'胜率':>6s}  {'总盈亏':>12s}  {'收益率':>8s}")
        for b in LABELS:
            sub = grp[grp["anchor_bin"] == b]
            if len(sub) == 0:
                print(f"  {b:<9s}{0:>5d}   {'—':>6s}")
                continue
            win = (sub["profit"] > 0).sum()
            total_profit = sub["profit"].sum()
            total_amt = sub["amount"].sum()
            ret = total_profit / total_amt if total_amt else 0.0
            print(f"  {b:<9s}{len(sub):>5d}  {win/len(sub):>6.1%}  {total_profit:>+12,.0f}  {ret:>+8.2%}")
        # 汇总行
        win = (grp["profit"] > 0).sum()
        total_profit = grp["profit"].sum()
        total_amt = grp["amount"].sum()
        ret = total_profit / total_amt if total_amt else 0.0
        print(f"  {'合计':<9s}{len(grp):>5d}  {win/len(grp):>6.1%}  {total_profit:>+12,.0f}  {ret:>+8.2%}")


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""
资金利用率分析：读 equity_curve.pkl（date/cash/mv/equity），统计仓位水平。

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/backtest/capital_utilization.py
"""
import os
import pandas as pd

BASE = r"c:\tool\RPS市场分析系统\bt_framework"
EQ = os.path.join(BASE, r"examples\strategies\limit_up_pullback\backtest\equity_curve.pkl")

df = pd.read_pickle(EQ)
df["date"] = pd.to_datetime(df["date"])
df["pos_ratio"] = df["mv"] / df["equity"]          # 每日仓位率（持仓市值/总资产）
df["cash_ratio"] = df["cash"] / df["equity"]       # 每日现金占比

n = len(df)
pos = df["pos_ratio"]

print(f"交易日 {n} 天（{df['date'].iloc[0].date()} ~ {df['date'].iloc[-1].date()}）\n")

print("== 仓位率（持仓市值 / 总资产）==")
print(f"  平均仓位率（时间加权）: {pos.mean():.1%}")
print(f"  中位仓位率            : {pos.median():.1%}")
print(f"  峰值持仓市值          : {df['mv'].max():,.0f} 元（对应总资产 {df.loc[df['mv'].idxmax(), 'equity']:,.0f}，仓位率 {pos.max():.1%}）")
print(f"  平均现金占比          : {df['cash_ratio'].mean():.1%}")
print(f"  平均每日持有股数      : { (df['mv'] / 100000).mean():.1f} 只当量\n")

bins = [0, 0.05, 0.30, 0.70, 0.95, 1.0001]
labels = ["空仓(<5%)", "轻仓(5~30%)", "半仓(30~70%)", "重仓(70~95%)", "满仓(>95%)"]
print("== 仓位率分布（交易日占比）==")
for i in range(len(labels)):
    lo, hi = bins[i], bins[i + 1]
    cnt = ((pos >= lo) & (pos < hi)).sum()
    print(f"  {labels[i]:<14s} {cnt:>5d} 天  {cnt/n:>6.1%}")

# 按年统计平均仓位率
df["year"] = df["date"].dt.year
print("\n== 分年度平均仓位率 ==")
for y, g in df.groupby("year"):
    print(f"  {y}: {g['pos_ratio'].mean():.1%}（{len(g)} 天）")

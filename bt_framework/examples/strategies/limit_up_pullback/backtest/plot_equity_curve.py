# -*- coding: utf-8 -*-
"""
绘制 7.3.2 回测资金增长曲线 → PNG

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/backtest/plot_equity_curve.py
"""
import os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

BASE = r"c:\tool\RPS市场分析系统\bt_framework"
EQ = os.path.join(BASE, r"examples\strategies\limit_up_pullback\backtest\equity_curve.pkl")
OUT = os.path.join(BASE, r"examples\strategies\limit_up_pullback\backtest\资金曲线_7.3.2.png")

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False

df = pd.read_pickle(EQ)
df["date"] = pd.to_datetime(df["date"])
df = df[df["date"] >= "2025-02-05"].reset_index(drop=True)  # 只画有效区间（分钟数据起点起，去掉2012~2024空仓）
capital = 1_000_000.0

fig, ax = plt.subplots(figsize=(13, 6.5), dpi=110)
ax.plot(df["date"], df["equity"], color="#c0392b", linewidth=1.4, label="总资产（现金+持仓市值）")
ax.axhline(capital, color="#999", linestyle="--", linewidth=1, label="初始本金 100万")

final = df["equity"].iloc[-1]
ret = final / capital - 1
peak = df["equity"].max()
drawdown = (df["equity"] - df["equity"].cummax()) / df["equity"].cummax()

ax.fill_between(df["date"], df["equity"], capital, where=df["equity"] >= capital,
                color="#c0392b", alpha=0.12)
ax.fill_between(df["date"], df["equity"], capital, where=df["equity"] < capital,
                color="#27ae60", alpha=0.12)

ax.set_title(f"涨停回调 7.3.2 资金增长曲线（锚点≤30%，单仓10万，本金100万，每日最多5只）", fontsize=13)
ax.set_xlabel("日期")
ax.set_ylabel("总资产（元）")
ax.legend(loc="upper left")
ax.grid(alpha=0.3)
ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v/1e4:.0f}万"))

ann = (f"期末：{final:,.0f} 元\n"
       f"收益率：{ret:+.2%}\n"
       f"峰值：{peak:,.0f} 元\n"
       f"最大回撤：{drawdown.min():.2%}")
ax.text(0.03, 0.96, ann, transform=ax.transAxes, va="top", fontsize=11,
        bbox=dict(boxstyle="round,pad=0.5", facecolor="#fff", edgecolor="#bbb", alpha=0.9))

fig.tight_layout()
fig.savefig(OUT)
print(f"已保存 → {OUT}")
print(f"期末 {final:,.0f} 元  收益率 {ret:+.2%}  峰值 {peak:,.0f} 元  最大回撤 {drawdown.min():.2%}")

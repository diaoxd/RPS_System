# -*- coding: utf-8 -*-
"""
导出每日资金明细（现金 + 股票市值）→ Excel，并打印资金利用率汇总。

口径：
  现金 = 每日收盘后账户剩余现金
  股票金额 = 持仓市值 = 持仓股数 × 当日收盘价
  总资产 = 现金 + 股票金额
  仓位率 = 股票金额 / 总资产

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/backtest/export_capital_utilization.py
"""
import os
import pandas as pd

BASE = r"c:\tool\RPS市场分析系统\bt_framework"
EQ = os.path.join(BASE, r"examples\strategies\limit_up_pullback\backtest\equity_curve.pkl")
OUT = os.path.join(BASE, r"examples\strategies\limit_up_pullback\backtest\资金利用率_每日明细.xlsx")

df = pd.read_pickle(EQ)
df["date"] = pd.to_datetime(df["date"])
df["仓位率"] = df["mv"] / df["equity"]
df["日期"] = df["date"].dt.strftime("%Y-%m-%d")

out = df[["日期", "cash", "mv", "equity", "仓位率"]].rename(columns={
    "cash": "现金", "mv": "股票金额(持仓市值)", "equity": "总资产",
})

with pd.ExcelWriter(OUT, engine="openpyxl") as xw:
    out.to_excel(xw, sheet_name="每日资金明细", index=False)
    ws = xw.sheets["每日资金明细"]
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = 20
    for i, cell in enumerate(ws[1], 1):  # 表头
        cell.font = cell.font.copy(bold=True)

# 有效区间统计（分钟数据起点后）
eff = df[df["date"] >= "2025-02-05"].reset_index(drop=True)
n = len(eff)
pos = eff["仓位率"]
print(f"已导出 → {OUT}\n")
print(f"有效区间 {eff['date'].iloc[0].date()} ~ {eff['date'].iloc[-1].date()}，共 {n} 个交易日\n")
print("== 每日资金利用率（有效区间）==")
print(f"  平均现金量    : {eff['cash'].mean():>12,.0f} 元（占总资产 { (eff['cash']/eff['equity']).mean():.1%}）")
print(f"  平均股票金额  : {eff['mv'].mean():>12,.0f} 元（占总资产 { (eff['mv']/eff['equity']).mean():.1%}）")
print(f"  平均总资产    : {eff['equity'].mean():>12,.0f} 元")
print(f"  平均仓位率    : {pos.mean():>12.1%}")
print(f"  中位仓位率    : {pos.median():>12.1%}")
print(f"  峰值股票金额  : {eff['mv'].max():>12,.0f} 元")
print(f"  满仓天数(>90%): {(pos>0.90).sum():>12d} 天 ({(pos>0.90).mean():.1%})")
print(f"  空仓天数(<5%) : {(pos<0.05).sum():>12d} 天 ({(pos<0.05).mean():.1%})")

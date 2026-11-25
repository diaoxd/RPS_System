# -*- coding: utf-8 -*-
"""
涨停回调模型回测交易 → Excel 明细 + 按股票盈亏汇总

读 trades.pkl，输出两个 sheet：
  Sheet1 交易明细：每笔买入/卖出/盈亏/收益率/持有天数/原因
  Sheet2 按股票汇总：每只股票的交易笔数、总盈亏、胜率

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/backtest/export_trades_excel.py
"""
import os
import re
import sys
from collections import defaultdict

import pandas as pd

PROJECT = r"c:\tool\RPS市场分析系统"
BACKTEST_DIR = os.path.join(PROJECT, r"bt_framework\examples\strategies\limit_up_pullback\backtest")
STOCK_NAMES = os.path.join(PROJECT, r"回测\display\kline-web\js\data\stock-name-dictionary.js")

# 可选 argv[1] 指定 trades 文件（相对 BACKTEST_DIR 或绝对），默认 trades.pkl
_trades = sys.argv[1] if len(sys.argv) > 1 else "trades.pkl"
TRADES = _trades if os.path.isabs(_trades) else os.path.join(BACKTEST_DIR, _trades)
_stem = os.path.splitext(os.path.basename(TRADES))[0]  # e.g. "trades_none"
_tag = _stem.replace("trades_", "").replace("trades", "")
OUT = os.path.join(BACKTEST_DIR, f"涨停回调回测交易明细{'_' + _tag if _tag else ''}.xlsx")

SIGNAL_DESC = {
    "7.1": "MACD金叉+MA20>MA60+MA60↑",
    "7.1.1": "MA5上穿MA20(MA20>MA60)",
    "7.2": "RSI进43-57+SKDJ金叉",
    "7.3.1": "MA5金叉MA10(价<MA60)",
    "7.3.2": "MA5金叉MA10(价∈MA60~20)",
    "7.3.3": "MA5金叉MA10(价>MA20)",
    "7.4": "EXP12金叉EXP50",
    "日线": "日线站上MA5+放量",
    "SKDJ金叉": "低位SKDJ金叉买入(K<50)",
    "破下沿站上0.192": "破下沿站上0.192买入",
}

CAPITAL = 300000


def strip_code(code):
    return code[2:] if code[:2] in ("SH", "SZ", "BJ") else code


def load_names():
    names = {}
    if os.path.exists(STOCK_NAMES):
        with open(STOCK_NAMES, "r", encoding="utf-8") as f:
            for m in re.finditer(r"'(\d+)':\s*'([^']*)'", f.read()):
                names[m.group(1)] = m.group(2)
    return names


def main():
    td = pd.read_pickle(TRADES)
    names = load_names()

    rows = []
    for _, r in td.iterrows():
        code = strip_code(r["code"])
        amount = float(r["amount"])
        sell_ratio = float(r["sell_ratio"])
        profit = float(r["profit"])
        pnl_pct = profit / (amount * sell_ratio) * 100 if sell_ratio > 0 else 0.0
        rows.append({
            "代码": code,
            "名称": names.get(code, ""),
            "信号": r["signal"],
            "信号说明": SIGNAL_DESC.get(r["signal"], r["signal"]),
            "级别": r["level"],
            "买入日期": pd.Timestamp(r["buy_date"]).strftime("%Y-%m-%d"),
            "买入时间": pd.Timestamp(r["buy_time"]).strftime("%Y-%m-%d %H:%M"),
            "买入价": round(float(r["buy_price"]), 3),
            "卖出日期": pd.Timestamp(r["sell_date"]).strftime("%Y-%m-%d"),
            "卖出价": round(float(r["sell_price"]), 3),
            "卖出比例": sell_ratio,
            "买入金额": round(amount, 0),
            "盈亏": round(profit, 2),
            "收益率%": round(pnl_pct, 2),
            "持有天数": int(r["hold_days"]),
            "卖出原因": r["reason"],
        })

    detail = pd.DataFrame(rows)

    # 按股票汇总
    summary = defaultdict(lambda: {"笔数": 0, "盈亏": 0.0, "盈利笔数": 0})
    for _, r in td.iterrows():
        code = strip_code(r["code"])
        s = summary[code]
        s["笔数"] += 1
        s["盈亏"] += float(r["profit"])
        if float(r["profit"]) > 0:
            s["盈利笔数"] += 1

    sum_rows = []
    for code, s in sorted(summary.items(), key=lambda kv: kv[1]["盈亏"], reverse=True):
        sum_rows.append({
            "代码": code,
            "名称": names.get(code, ""),
            "交易笔数": s["笔数"],
            "盈利笔数": s["盈利笔数"],
            "胜率%": round(s["盈利笔数"] / s["笔数"] * 100, 1),
            "总盈亏": round(s["盈亏"], 2),
        })
    summ = pd.DataFrame(sum_rows)

    # 写 Excel（带格式）
    with pd.ExcelWriter(OUT, engine="openpyxl") as w:
        detail.to_excel(w, sheet_name="交易明细", index=False)
        summ.to_excel(w, sheet_name="按股票汇总", index=False)

        # 列宽自适应 + 表头加粗
        from openpyxl.styles import Font, PatternFill, Alignment
        from openpyxl.utils import get_column_letter
        for ws in w.book.worksheets:
            for cell in ws[1]:
                cell.font = Font(bold=True)
                cell.fill = PatternFill("solid", fgColor="DDEBF7")
                cell.alignment = Alignment(horizontal="center", vertical="center")
            for i, col in enumerate(ws.columns, 1):
                max_len = max(len(str(c.value)) if c.value is not None else 0 for c in col)
                ws.column_dimensions[get_column_letter(i)].width = min(max(max_len + 2, 8), 40)

    total_profit = td["profit"].sum()
    win = (td["profit"] > 0).sum()
    print(f"已导出: {OUT}")
    print(f"  交易 {len(td)} 笔，涉及 {len(summary)} 只股票")
    print(f"  总盈亏 {total_profit:+,.0f}  收益率 {total_profit/CAPITAL:+.2%}")
    print(f"  胜率 {win/len(td):.1%}（{win}/{len(td)}）")
    print(f"  Sheet1 交易明细 {len(detail)} 行 | Sheet2 按股票汇总 {len(summ)} 行")


if __name__ == "__main__":
    main()

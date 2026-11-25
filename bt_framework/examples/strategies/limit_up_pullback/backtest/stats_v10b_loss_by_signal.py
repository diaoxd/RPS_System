# -*- coding: utf-8 -*-
"""v10b 亏损二级细分：卖出信号 × 买入信号 交叉，降序 → Excel（明细 + 透视）"""
import json
from collections import defaultdict

import pandas as pd
import redis

PROJECT = r"c:\tool\RPS市场分析系统"
OUT = PROJECT + r"\bt_framework\examples\strategies\limit_up_pullback\backtest\v10b亏损按策略统计.xlsx"

# 买入 reason(中文) → 原始买入信号名
REV_SIGNAL = {
    "破下沿站上0.192买入": "破下沿站上0.192",
    "低位SKDJ金叉买入(K<50)": "SKDJ金叉",
}


def main():
    r = redis.Redis(host="127.0.0.1", port=6379, db=0, decode_responses=True)
    r.ping()
    codes = json.loads(r.get("bt_trade_pullback_v10b:stock_list"))

    # (卖出信号, 买入信号) → {pnl, n, win}
    agg = defaultdict(lambda: {"pnl": 0.0, "n": 0, "win": 0})

    for c in codes:
        daily = json.loads(r.get(f"bt_trade_pullback_v10b:{c}"))
        # buy_key (buy_time, buy_price) → 买入信号
        buy_sig = {}
        for x in daily:
            if x["type"] == "buy":
                key = (x["date"], round(x["price"], 4))
                buy_sig[key] = REV_SIGNAL.get(x["reason"], x["reason"])
        for x in daily:
            if x["type"] != "sell":
                continue
            key = (x["buy_date"], round(x["buy_price"], 4))
            bsig = buy_sig.get(key, "未知")
            rs = x["reason"]
            pnl = x["matched_shares"] * (x["price"] - x["buy_price"])
            a = agg[(rs, bsig)]
            a["pnl"] += pnl
            a["n"] += 1
            if pnl > 0:
                a["win"] += 1

    rows = []
    for (rs, bsig), a in agg.items():
        rows.append({
            "卖出信号": rs,
            "买入信号": bsig,
            "卖出笔数": a["n"],
            "盈利笔数": a["win"],
            "胜率%": round(a["win"] / a["n"] * 100, 1) if a["n"] else 0.0,
            "总盈亏(元)": round(a["pnl"], 0),
        })
    df = pd.DataFrame(rows).sort_values("总盈亏(元)", ascending=True)  # 亏损最大的在前
    total_pnl = df["总盈亏(元)"].sum()
    total_n = df["卖出笔数"].sum()
    print(df.to_string(index=False))
    print(f"\n合计：{len(df)} 个组合，卖出 {total_n} 笔，总盈亏 {total_pnl:+,.0f} 元")

    # 透视表：行=卖出信号，列=买入信号，值=总盈亏(元)
    pivot = df.pivot_table(index="卖出信号", columns="买入信号",
                           values="总盈亏(元)", aggfunc="sum", fill_value=0)
    pivot = pivot.sort_values(by=pivot.columns[0], ascending=True) if len(pivot.columns) else pivot
    print("\n透视表(行=卖出信号, 列=买入信号, 值=总盈亏):")
    print(pivot.to_string())

    with pd.ExcelWriter(OUT, engine="openpyxl") as w:
        df.to_excel(w, index=False, sheet_name="交叉明细")
        ws = w.sheets["交叉明细"]
        ws.cell(row=len(df) + 3, column=5, value="合计总盈亏(元)")
        ws.cell(row=len(df) + 3, column=6, value=round(total_pnl, 0))
        ws.cell(row=len(df) + 4, column=5, value="合计卖出笔数")
        ws.cell(row=len(df) + 4, column=6, value=total_n)
        pivot.to_excel(w, sheet_name="透视表")
    print(f"\n已保存 → {OUT}")


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""
导出当前回测成交明细 → Excel（含股票名称），并按信号打印汇总。

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/backtest/export_trade_detail.py
"""
import os
import pandas as pd

BASE = r"c:\tool\RPS市场分析系统\bt_framework"
TRADES = os.path.join(BASE, r"examples\strategies\limit_up_pullback\backtest\trades.pkl")
NAME = r"c:\tool\RPS市场分析系统\stock_code_name_mapping.csv"
OUT = os.path.join(BASE, r"examples\strategies\limit_up_pullback\backtest\成交明细.xlsx")


def main():
    td = pd.read_pickle(TRADES)
    nm = pd.read_csv(NAME)
    nm_map = dict(zip(nm["stock_code"], nm["stock_name"]))

    td = td.sort_values(["signal", "buy_date", "code"]).reset_index(drop=True)
    td["名称"] = td["code"].map(nm_map).fillna("")
    td["买入日"] = pd.to_datetime(td["buy_date"]).dt.strftime("%Y-%m-%d")
    td["卖出日"] = pd.to_datetime(td["sell_date"]).dt.strftime("%Y-%m-%d")

    out = td[[
        "signal", "code", "名称", "买入日", "buy_price", "卖出日", "sell_price",
        "profit", "hold_days", "reason", "amount",
    ]].rename(columns={
        "signal": "信号", "code": "代码", "buy_price": "买入价", "sell_price": "卖出价",
        "profit": "盈亏", "hold_days": "持有天", "reason": "卖出原因", "amount": "投入金额",
    })

    with pd.ExcelWriter(OUT, engine="openpyxl") as xw:
        out.to_excel(xw, sheet_name="成交明细", index=False)
        # 各信号汇总 sheet
        summary_rows = []
        for s, g in td.groupby("signal"):
            win = (g["profit"] > 0).sum()
            summary_rows.append({
                "信号": s, "笔数": len(g), "胜率": f"{win/len(g):.1%}",
                "总盈亏": round(g["profit"].sum(), 0),
                "平均单笔": round(g["profit"].mean(), 0),
                "平均持有天": round(g["hold_days"].mean(), 1),
            })
        pd.DataFrame(summary_rows).to_excel(xw, sheet_name="信号汇总", index=False)
        ws = xw.sheets["成交明细"]
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = 11

    print(f"已导出 → {OUT}")
    print(f"总成交 {len(td)} 笔\n")
    print(pd.DataFrame(summary_rows).to_string(index=False))


if __name__ == "__main__":
    main()

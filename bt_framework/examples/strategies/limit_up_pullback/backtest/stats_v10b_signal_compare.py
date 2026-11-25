# -*- coding: utf-8 -*-
"""v10b 两个买入信号对比：胜率 / 收益率（按买入笔聚合）"""
import json
from collections import defaultdict

import pandas as pd
import redis

OUT = r"c:\tool\RPS市场分析系统\bt_framework\examples\strategies\limit_up_pullback\backtest\v10b买入信号对比.xlsx"

REV_SIGNAL = {
    "低位SKDJ金叉买入(K<50)": "SKDJ金叉",
    "破下沿站上0.192买入": "破下沿站上0.192",
}


def main():
    r = redis.Redis(host="127.0.0.1", port=6379, db=0, decode_responses=True)
    r.ping()
    codes = json.loads(r.get("bt_trade_pullback_v10b:stock_list"))

    # signal → 统计
    agg = defaultdict(lambda: {"n_buy": 0, "win": 0, "pnl": 0.0, "cost": 0.0,
                               "pnl_win": 0.0, "pnl_loss": 0.0})

    for c in codes:
        daily = json.loads(r.get(f"bt_trade_pullback_v10b:{c}"))
        # buy 索引：key → signal + 累计盈亏
        buys = {}
        for x in daily:
            if x["type"] == "buy":
                sig = REV_SIGNAL.get(x["reason"])
                if sig is None:
                    continue
                key = (x["date"], round(x["price"], 4))
                buys[key] = {"sig": sig, "cost": x["price"] * x["total_shares"], "pnl": 0.0}
        for x in daily:
            if x["type"] != "sell":
                continue
            key = (x["buy_date"], round(x["buy_price"], 4))
            if key in buys:
                buys[key]["pnl"] += x["matched_shares"] * (x["price"] - x["buy_price"])

        for b in buys.values():
            a = agg[b["sig"]]
            a["n_buy"] += 1
            a["cost"] += b["cost"]
            pnl = b["pnl"]
            a["pnl"] += pnl
            if pnl > 0:
                a["win"] += 1
                a["pnl_win"] += pnl
            else:
                a["pnl_loss"] += pnl

    rows = []
    for sig, a in agg.items():
        n_win, n_loss = a["win"], a["n_buy"] - a["win"]
        rows.append({
            "买入信号": sig,
            "买入笔数": a["n_buy"],
            "盈利笔数": a["win"],
            "亏损笔数": n_loss,
            "胜率%": round(a["win"] / a["n_buy"] * 100, 1) if a["n_buy"] else 0.0,
            "总盈亏(元)": round(a["pnl"], 0),
            "总投入(元)": round(a["cost"], 0),
            "收益率%": round(a["pnl"] / a["cost"] * 100, 2) if a["cost"] else 0.0,
            "平均单笔盈利(元)": round(a["pnl_win"] / a["win"], 0) if a["win"] else 0,
            "平均单笔亏损(元)": round(a["pnl_loss"] / n_loss, 0) if n_loss else 0,
            "盈亏比": round((a["pnl_win"] / a["win"]) / (-a["pnl_loss"] / n_loss), 2) if a["win"] and n_loss else 0,
        })
    df = pd.DataFrame(rows).sort_values("收益率%", ascending=False)
    print(df.to_string(index=False))

    with pd.ExcelWriter(OUT, engine="openpyxl") as w:
        df.to_excel(w, index=False, sheet_name="买入信号对比")
    print(f"\n已保存 → {OUT}")


if __name__ == "__main__":
    main()

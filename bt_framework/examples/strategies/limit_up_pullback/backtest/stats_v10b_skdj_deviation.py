# -*- coding: utf-8 -*-
"""v10b SKDJ金叉：获胜/亏损交易 与 乖离率档位 的关系（一维 + 二维16组合）

乖离率：锚点乖离率 = 锚点日收盘/日线MA60-1；买入乖离率 = 金叉日收盘/日线MA60-1
分档：<10% / 10-20% / 20-30% / >30%
获胜 = 盈亏>0；亏损 = 盈亏<0
输出 6 个 sheet：获胜×锚点 / 获胜×买入 / 获胜×二维16 / 亏损×锚点 / 亏损×买入 / 亏损×二维16
"""
import json
import os
from collections import defaultdict

import pandas as pd
import redis

BASE = r"c:\tool\RPS市场分析系统\bt_framework"
SIGNALS = os.path.join(BASE, r"examples\strategies\limit_up_pullback\signal\signals.pkl")
DAILY = os.path.join(BASE, r"data\stock_daily_enhanced.pkl")
OUT = os.path.join(BASE, r"examples\strategies\limit_up_pullback\backtest\v10b_SKDJ乖离率分析.xlsx")
ORDER = ["<10%", "10-20%", "20-30%", ">30%"]


def bucket(d):
    if d < 0.10:
        return "<10%"
    if d < 0.20:
        return "10-20%"
    if d < 0.30:
        return "20-30%"
    return ">30%"


def main():
    r = redis.Redis(host="127.0.0.1", port=6379, db=0, decode_responses=True)
    r.ping()
    codes = json.loads(r.get("bt_trade_pullback_v10b:stock_list"))

    # 1) signals：SKDJ金叉 (code, signal_time) → limit_date
    sig = pd.read_pickle(SIGNALS)
    skdj = sig[sig["signal"] == "SKDJ金叉"]
    sig_map = dict(zip(zip(skdj["code"], skdj["signal_time"]), skdj["limit_date"]))
    codes_needed = set(skdj["code"])
    code6_to_full = {c[-6:]: c for c in codes_needed}

    # 2) daily：code → {date: (close, ma60)}
    daily = pd.read_pickle(DAILY)
    sub = daily[daily["code"].isin(codes_needed)][["code", "date", "Close", "ma60"]]
    del daily
    dm = {}
    for c, g in sub.groupby("code", sort=False):
        dm[c] = dict(zip(g["date"], zip(g["Close"], g["ma60"])))
    del sub
    print("数据准备完成")

    def dev(code, date):
        rec = dm.get(code, {}).get(date)
        if rec is None:
            return None
        close, ma60 = rec
        if pd.isna(ma60) or ma60 <= 0:
            return None
        return close / ma60 - 1

    # 3) 遍历 Redis，按 buy 聚合盈亏，分获胜/亏损 两组 × 一维/二维
    W = defaultdict(lambda: {"n": 0, "pnl": 0.0})   # 获胜
    L = defaultdict(lambda: {"n": 0, "pnl": 0.0})   # 亏损
    for c in codes:
        full = code6_to_full.get(c, c)
        daily_arr = json.loads(r.get(f"bt_trade_pullback_v10b:{c}"))
        buys = {}
        for x in daily_arr:
            if x["type"] == "buy" and "SKDJ" in x["reason"]:
                bd = pd.Timestamp(x["date"])
                key = (x["date"], round(x["price"], 4))
                anchor_date = sig_map.get((full, bd))
                buys[key] = {
                    "anchor_dev": dev(full, anchor_date) if anchor_date is not None else None,
                    "buy_dev": dev(full, bd),
                    "pnl": 0.0,
                }
        for x in daily_arr:
            if x["type"] != "sell":
                continue
            key = (x["buy_date"], round(x["buy_price"], 4))
            if key in buys:
                buys[key]["pnl"] += x["matched_shares"] * (x["price"] - x["buy_price"])

        for b in buys.values():
            pnl = b["pnl"]
            if pnl == 0:
                continue
            T = W if pnl > 0 else L
            ad, bd = b["anchor_dev"], b["buy_dev"]
            ab = bucket(ad) if ad is not None else None
            bb = bucket(bd) if bd is not None else None
            if ab is not None:
                a = T[("anchor", ab)]
                a["n"] += 1
                a["pnl"] += pnl
            if bb is not None:
                a = T[("buy", bb)]
                a["n"] += 1
                a["pnl"] += pnl
            if ab is not None and bb is not None:
                a = T[("2d", ab, bb)]
                a["n"] += 1
                a["pnl"] += pnl

    def dim_df(T, key_prefix):
        """一维表"""
        rows = []
        for bk in ORDER:
            a = T.get((key_prefix, bk), {"n": 0, "pnl": 0.0})
            rows.append({
                "档位": bk,
                "笔数": a["n"],
                "总盈亏(元)": round(a["pnl"], 0),
                "平均单笔(元)": round(a["pnl"] / a["n"], 0) if a["n"] else 0,
            })
        return pd.DataFrame(rows)

    def dim2_df(T):
        """二维 16 组合表"""
        rows = []
        for ab in ORDER:
            for bb in ORDER:
                a = T.get(("2d", ab, bb), {"n": 0, "pnl": 0.0})
                rows.append({
                    "锚点乖离率": ab,
                    "买入乖离率": bb,
                    "笔数": a["n"],
                    "总盈亏(元)": round(a["pnl"], 0),
                    "平均单笔(元)": round(a["pnl"] / a["n"], 0) if a["n"] else 0,
                })
        return pd.DataFrame(rows)

    win = {
        "获胜_锚点乖离率": dim_df(W, "anchor"),
        "获胜_买入乖离率": dim_df(W, "buy"),
        "获胜_二维16组合": dim2_df(W),
    }
    loss = {
        "亏损_锚点乖离率": dim_df(L, "anchor"),
        "亏损_买入乖离率": dim_df(L, "buy"),
        "亏损_二维16组合": dim2_df(L),
    }

    for name, df in {**win, **loss}.items():
        print(f"\n===== {name} =====")
        print(df.to_string(index=False))

    with pd.ExcelWriter(OUT, engine="openpyxl") as w:
        for name, df in win.items():
            df.to_excel(w, index=False, sheet_name=name)
        for name, df in loss.items():
            df.to_excel(w, index=False, sheet_name=name)
    print(f"\n已保存 → {OUT}")


if __name__ == "__main__":
    main()

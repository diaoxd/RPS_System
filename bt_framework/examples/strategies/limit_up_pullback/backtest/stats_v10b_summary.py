# -*- coding: utf-8 -*-
"""v10b 策略收益统计分析（统一口径，按信号细分乖离率）

口径：同一股票同一天双信号（SKDJ+破下沿 同价）盈亏平均分摊。

sheet：
  1. 买入信号对比（胜率/收益率/盈亏比）
  2~8.  SKDJ金叉：二维胜亏对比 + 获胜/亏损 × 锚点/买入 × 一维/二维
  9~15. 破下沿站上0.192：同上
"""
import json
import os
from collections import defaultdict

import pandas as pd
import redis

BASE = r"c:\tool\RPS市场分析系统\bt_framework"
SIGNALS = os.path.join(BASE, r"examples\strategies\limit_up_pullback\signal\signals.pkl")
DAILY = os.path.join(BASE, r"data\stock_daily_enhanced.pkl")
OUT = os.path.join(BASE, r"examples\strategies\limit_up_pullback\backtest\策略收益统计总报表.xlsx")
ORDER = ["<10%", "10-20%", "20-30%", ">30%"]
SIGS = ["SKDJ金叉", "破下沿站上0.192"]
REV_SIGNAL = {
    "低位SKDJ金叉买入(K<50)": "SKDJ金叉",
    "破下沿站上0.192买入": "破下沿站上0.192",
}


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

    # signals：两个信号统一 (code, signal_time) → (limit_date, signal)
    sig = pd.read_pickle(SIGNALS)
    m = sig["signal"].isin(SIGS)
    sub_sig = sig[m]
    sig_map = dict(zip(zip(sub_sig["code"], sub_sig["signal_time"]),
                       zip(sub_sig["limit_date"], sub_sig["signal"])))
    code6_to_full = {c[-6:]: c for c in set(sub_sig["code"])}

    # daily → {code: {date: (close, ma60)}}
    daily = pd.read_pickle(DAILY)
    sub = daily[daily["code"].isin(set(sub_sig["code"]))][["code", "date", "Close", "ma60"]]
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

    # 统计容器
    sig_agg = defaultdict(lambda: {"n": 0, "win": 0, "pnl": 0.0, "cost": 0.0,
                                   "pnl_win": 0.0, "pnl_loss": 0.0})
    # dev_stat[signal]["W"/"L"] → agg
    dev_stat = {s: {"W": defaultdict(lambda: {"n": 0, "pnl": 0.0}),
                    "L": defaultdict(lambda: {"n": 0, "pnl": 0.0})} for s in SIGS}

    for c in codes:
        full = code6_to_full.get(c, c)
        arr = json.loads(r.get(f"bt_trade_pullback_v10b:{c}"))
        blist = []
        for x in arr:
            if x["type"] != "buy":
                continue
            sig_name = REV_SIGNAL.get(x["reason"])
            if sig_name is None:
                continue
            bd = pd.Timestamp(x["date"])
            info = sig_map.get((full, bd))
            limit_date = info[0] if info is not None else None
            blist.append({
                "sig": sig_name,
                "date": x["date"],
                "price": round(x["price"], 4),
                "cost": x["price"] * x["total_shares"],
                "pnl": 0.0,
                "anchor_dev": dev(full, limit_date) if limit_date is not None else None,
                "buy_dev": dev(full, bd),
            })
        for x in arr:
            if x["type"] != "sell":
                continue
            bd, bp = x["buy_date"], round(x["buy_price"], 4)
            matched = [b for b in blist if b["date"] == bd and b["price"] == bp]
            if not matched:
                continue
            share = x["matched_shares"] * (x["price"] - x["buy_price"]) / len(matched)
            for b in matched:
                b["pnl"] += share

        for b in blist:
            pnl = b["pnl"]
            sa = sig_agg[b["sig"]]
            sa["n"] += 1
            sa["cost"] += b["cost"]
            sa["pnl"] += pnl
            if pnl > 0:
                sa["win"] += 1
                sa["pnl_win"] += pnl
            else:
                sa["pnl_loss"] += pnl
            if pnl == 0:
                continue
            T = dev_stat[b["sig"]]["W" if pnl > 0 else "L"]
            ab = bucket(b["anchor_dev"]) if b["anchor_dev"] is not None else None
            bb = bucket(b["buy_dev"]) if b["buy_dev"] is not None else None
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

    # ── 买入信号对比 ──
    rows = []
    for s, a in sig_agg.items():
        n_loss = a["n"] - a["win"]
        rows.append({
            "买入信号": s,
            "买入笔数": a["n"],
            "盈利笔数": a["win"],
            "亏损笔数": n_loss,
            "胜率%": round(a["win"] / a["n"] * 100, 1) if a["n"] else 0.0,
            "总盈亏(元)": round(a["pnl"], 0),
            "总投入(元)": round(a["cost"], 0),
            "收益率%": round(a["pnl"] / a["cost"] * 100, 2) if a["cost"] else 0.0,
            "平均单笔盈利(元)": round(a["pnl_win"] / a["win"], 0) if a["win"] else 0,
            "平均单笔亏损(元)": round(a["pnl_loss"] / n_loss, 0) if n_loss else 0,
            "盈亏比": round((a["pnl_win"] / a["win"]) / (-a["pnl_loss"] / n_loss), 2) if a["win"] and n_loss else 0,
        })
    df_sig = pd.DataFrame(rows).sort_values("收益率%", ascending=False)

    def dim1_df(T, prefix):
        out = []
        for bk in ORDER:
            a = T.get((prefix, bk), {"n": 0, "pnl": 0.0})
            out.append({
                "档位": bk,
                "笔数": a["n"],
                "总盈亏(元)": round(a["pnl"], 0),
                "平均单笔(元)": round(a["pnl"] / a["n"], 0) if a["n"] else 0,
            })
        return pd.DataFrame(out)

    def dim2_df(T):
        out = []
        for ab in ORDER:
            for bb in ORDER:
                a = T.get(("2d", ab, bb), {"n": 0, "pnl": 0.0})
                out.append({
                    "锚点乖离率": ab,
                    "买入乖离率": bb,
                    "笔数": a["n"],
                    "总盈亏(元)": round(a["pnl"], 0),
                    "平均单笔(元)": round(a["pnl"] / a["n"], 0) if a["n"] else 0,
                })
        return pd.DataFrame(out)

    def dim2_compare(W, L):
        out = []
        for ab in ORDER:
            for bb in ORDER:
                wa = W.get(("2d", ab, bb), {"n": 0, "pnl": 0.0})
                la = L.get(("2d", ab, bb), {"n": 0, "pnl": 0.0})
                w_n, l_n = wa["n"], la["n"]
                w_avg = wa["pnl"] / w_n if w_n else 0
                l_avg = la["pnl"] / l_n if l_n else 0
                out.append({
                    "锚点乖离率": ab,
                    "买入乖离率": bb,
                    "获胜笔数": w_n,
                    "获胜总盈利(元)": round(wa["pnl"], 0),
                    "获胜单笔盈利(元)": round(w_avg, 0),
                    "亏损笔数": l_n,
                    "亏损总亏损(元)": round(la["pnl"], 0),
                    "亏损单笔亏损(元)": round(l_avg, 0),
                    "盈亏比": round(w_avg / abs(l_avg), 2) if l_avg else 0,
                })
        return pd.DataFrame(out)

    def dim2_full():
        """大统计报表：买入信号 × 锚点档 × 买入档，含胜/亏笔数、总盈亏、单笔、盈亏比、净盈亏"""
        out = []
        for s in SIGS:
            W, L = dev_stat[s]["W"], dev_stat[s]["L"]
            for ab in ORDER:
                for bb in ORDER:
                    wa = W.get(("2d", ab, bb), {"n": 0, "pnl": 0.0})
                    la = L.get(("2d", ab, bb), {"n": 0, "pnl": 0.0})
                    w_n, l_n = wa["n"], la["n"]
                    w_avg = wa["pnl"] / w_n if w_n else 0
                    l_avg = la["pnl"] / l_n if l_n else 0
                    total = w_n + l_n
                    out.append({
                        "买入信号": s,
                        "锚点乖离率": ab,
                        "买入乖离率": bb,
                        "胜笔数": w_n,
                        "亏笔数": l_n,
                        "总笔数": total,
                        "胜率%": round(w_n / total * 100, 1) if total else 0.0,
                        "胜总盈利(元)": round(wa["pnl"], 0),
                        "亏总亏损(元)": round(la["pnl"], 0),
                        "净盈亏(元)": round(wa["pnl"] + la["pnl"], 0),
                        "胜单笔盈利(元)": round(w_avg, 0),
                        "亏单笔亏损(元)": round(l_avg, 0),
                        "盈亏比": round(w_avg / abs(l_avg), 2) if l_avg else 0,
                    })
        return pd.DataFrame(out)

    sheets = {"总统计报表": dim2_full(), "买入信号对比": df_sig}
    for s in SIGS:
        W, L = dev_stat[s]["W"], dev_stat[s]["L"]
        prefix = s + "_"
        sheets[prefix + "二维组合胜亏对比"] = dim2_compare(W, L)
        sheets[prefix + "获胜_锚点乖离率"] = dim1_df(W, "anchor")
        sheets[prefix + "获胜_买入乖离率"] = dim1_df(W, "buy")
        sheets[prefix + "获胜_二维16组合"] = dim2_df(W)
        sheets[prefix + "亏损_锚点乖离率"] = dim1_df(L, "anchor")
        sheets[prefix + "亏损_买入乖离率"] = dim1_df(L, "buy")
        sheets[prefix + "亏损_二维16组合"] = dim2_df(L)

    for name, df in sheets.items():
        if name in ("总统计报表", "买入信号对比"):
            print(f"\n===== {name} =====")
            print(df.to_string(index=False))

    with pd.ExcelWriter(OUT, engine="openpyxl") as w:
        for name, df in sheets.items():
            df.to_excel(w, index=False, sheet_name=name[:31])
    print(f"\n已保存 → {OUT}（共 {len(sheets)} 个 sheet）")


if __name__ == "__main__":
    main()

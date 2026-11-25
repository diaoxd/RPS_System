# -*- coding: utf-8 -*-
"""
7.3.2 锚点涨幅三档 细节统计 → Excel

口径（同 anchor_return_stats.py）：
  锚点涨幅 = 涨停日收盘价 / 涨停日前11交易日最低点 - 1
  分档 = ≤30% / 30%~50% / >50%
  收益率 = 该档总盈亏 / 该档总投入金额

输出两个 sheet：
  Sheet1「三档汇总」：分档 × 统计指标对比表
  Sheet2「交易明细」：每笔交易 + 锚点涨幅 + 档位

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/backtest/anchor_return_detail.py
"""
import os
import numpy as np
import pandas as pd

BASE = r"c:\tool\RPS市场分析系统\bt_framework"
DAILY = os.path.join(BASE, r"data\stock_daily_enhanced.pkl")
CAND = os.path.join(BASE, r"examples\strategies\limit_up_pullback\select\candidates.pkl")
SIG = os.path.join(BASE, r"examples\strategies\limit_up_pullback\signal\signals.pkl")
TRADES = os.path.join(BASE, r"examples\strategies\limit_up_pullback\backtest\trades.pkl")
OUT = os.path.join(BASE, r"examples\strategies\limit_up_pullback\backtest\7.3.2_锚点涨幅三档统计.xlsx")

BINS = [-np.inf, 0.30, 0.50, np.inf]
LABELS = ["≤30%", "30%~50%", ">50%"]


def main():
    # ① 锚点涨幅 map
    daily = pd.read_pickle(DAILY)
    daily_map = {c: g.reset_index(drop=True) for c, g in daily.groupby("code")}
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
    del daily, daily_map

    # ② signals → (code, signal) → [(signal_time, limit_date)]
    sig = pd.read_pickle(SIG)
    sig = sig[sig["level"] != "5分钟(做T)"].reset_index(drop=True)
    sig["signal_time"] = pd.to_datetime(sig["signal_time"])
    sig["limit_date"] = pd.to_datetime(sig["limit_date"])
    sig_groups = {}
    for r in sig.itertuples():
        sig_groups.setdefault((r.code, r.signal), []).append((r.signal_time, r.limit_date))

    # ③ trades → 筛 7.3.2 + 关联锚点涨幅
    td = pd.read_pickle(TRADES)
    td["buy_time"] = pd.to_datetime(td["buy_time"])
    td = td[td["signal"] == "7.3.2"].reset_index(drop=True)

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
    td["anchor_bin"] = pd.cut(td["anchor_ret"], bins=BINS, labels=LABELS, right=True)
    print(f"7.3.2 交易 {len(td)} 笔，关联锚点涨幅 {td['anchor_ret'].notna().sum()} 笔")

    # ④ 三档汇总统计
    rows = []
    for b in LABELS:
        sub = td[td["anchor_bin"] == b]
        n = len(sub)
        if n == 0:
            rows.append({"档位": b, "笔数": 0})
            continue
        win = sub[sub["profit"] > 0]
        loss = sub[sub["profit"] <= 0]
        total_profit = sub["profit"].sum()
        total_amt = sub["amount"].sum()
        # 卖出原因分布
        rc = sub["reason"].value_counts().to_dict()
        rows.append({
            "档位": b,
            "笔数": n,
            "胜率": f"{len(win)/n:.1%}",
            "总盈亏": round(total_profit, 0),
            "收益率": f"{total_profit/total_amt:.2%}" if total_amt else "—",
            "平均单笔": round(sub["profit"].mean(), 0),
            "中位单笔": round(sub["profit"].median(), 0),
            "平均持有天": round(sub["hold_days"].mean(), 1),
            "盈利笔均": round(win["profit"].mean(), 0) if len(win) else "—",
            "亏损笔均": round(loss["profit"].mean(), 0) if len(loss) else "—",
            "盈亏比": round(abs(win["profit"].mean() / loss["profit"].mean()), 2) if len(win) and len(loss) and loss["profit"].mean() != 0 else "—",
            "最大盈利": round(sub["profit"].max(), 0),
            "最大亏损": round(sub["profit"].min(), 0),
            "止损笔": rc.get("止损", 0),
            "止损占比": f"{rc.get('止损', 0)/n:.1%}",
            "止盈50%笔": rc.get("止盈50%", 0),
            "止盈50%占比": f"{rc.get('止盈50%', 0)/n:.1%}",
            "破MA5清仓笔": rc.get("破MA5清仓", 0),
            "破MA5占比": f"{rc.get('破MA5清仓', 0)/n:.1%}",
            "到期平仓笔": rc.get("到期平仓", 0),
        })
    summary = pd.DataFrame(rows)

    # ⑤ 交易明细
    detail = td.copy()
    detail["code"] = detail["code"].str.replace("SH", "SH", regex=False).str.replace("SZ", "SZ", regex=False)
    detail["锚点涨幅"] = (detail["anchor_ret"] * 100).round(1).astype(str) + "%"
    detail_out = detail[[
        "code", "buy_date", "buy_price", "sell_date", "sell_price",
        "profit", "hold_days", "reason", "锚点涨幅", "anchor_bin", "amount",
    ]].rename(columns={
        "code": "代码", "buy_date": "买入日", "buy_price": "买入价", "sell_date": "卖出日",
        "sell_price": "卖出价", "profit": "盈亏", "hold_days": "持有天数", "reason": "卖出原因",
        "anchor_bin": "档位", "amount": "投入金额",
    })
    detail_out = detail_out.sort_values(["档位", "盈亏"], ascending=[True, False])

    # ⑥ 导出 Excel
    with pd.ExcelWriter(OUT, engine="openpyxl") as xw:
        summary.to_excel(xw, sheet_name="三档汇总", index=False)
        detail_out.to_excel(xw, sheet_name="交易明细", index=False)
        # 三档汇总列宽
        ws = xw.sheets["三档汇总"]
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = 12
    print(f"已导出 → {OUT}")
    print(summary.to_string(index=False))


if __name__ == "__main__":
    main()

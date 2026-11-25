# -*- coding: utf-8 -*-
"""分析 60分钟前复权 低价值股：负价股 + 低于0.5元股 的明细与首次出现时间。

读 minute_60_qfq.pkl，对每只股票扫描 close：
  负价股    = 存在 close < 0       → 记录首次/末次负价日期、负价根数
  低于0.5元 = 存在 close < 0.5     → 记录首次/末次 <0.5 日期、根数

输出 Excel（负价股明细 / 低于0.5元明细 两 sheet）+ 终端按月分布摘要。

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/data_prep/analyze_qfq_low_price.py
"""
import os

import pandas as pd

PKL = r"c:\tool\RPS市场分析系统\bt_framework\data\minute_60_qfq.pkl"
OUT = r"c:\tool\RPS市场分析系统\bt_framework\data\minute_60_qfq_low_price_detail.xlsx"


def _first_last(dates, mask):
    d = dates[mask]
    return d.iloc[0], d.iloc[-1], int(mask.sum())


def main():
    data = pd.read_pickle(PKL)
    print(f"读取 {len(data)} 只 60分钟前复权数据，扫描低价值 ...", flush=True)

    neg_rows, low_rows = [], []
    for code, df in data.items():
        c = df["close"].astype(float)
        dates = df["date"].astype(str)   # "2020/01/02"
        total = len(df)

        neg_mask = c < 0
        if neg_mask.any():
            first, last, cnt = _first_last(dates, neg_mask)
            neg_rows.append({
                "code": code, "首次负价日": first, "末次负价日": last,
                "负价根数": cnt, "总根数": total,
                "负价占比%": round(cnt / total * 100, 2),
            })

        low_mask = c < 0.5
        if low_mask.any():
            first, last, cnt = _first_last(dates, low_mask)
            low_rows.append({
                "code": code, "首次<0.5日": first, "末次<0.5日": last,
                "<0.5根数": cnt, "总根数": total,
                "<0.5占比%": round(cnt / total * 100, 2),
            })

    neg_df = pd.DataFrame(neg_rows).sort_values("首次负价日")
    low_df = pd.DataFrame(low_rows).sort_values("首次<0.5日")

    with pd.ExcelWriter(OUT, engine="openpyxl") as w:
        neg_df.to_excel(w, sheet_name="负价股明细", index=False)
        low_df.to_excel(w, sheet_name="低于0.5元明细", index=False)
    print(f"明细已写: {OUT}（负价 {len(neg_df)} 只 / 低于0.5 {len(low_df)} 只）\n", flush=True)

    # ── 终端摘要：按首次时间按月分布 ──
    def month_dist(df, col):
        s = pd.to_datetime(df[col], format="%Y/%m/%d").dt.to_period("M").astype(str)
        return s.value_counts().sort_index()

    print("===== 负价股首次变负时间分布（按月） =====", flush=True)
    for m, cnt in month_dist(neg_df, "首次负价日").items():
        print(f"  {m}: {cnt} 只", flush=True)

    print("\n===== 低于0.5元股首次跌破时间分布（按月） =====", flush=True)
    for m, cnt in month_dist(low_df, "首次<0.5日").items():
        print(f"  {m}: {cnt} 只", flush=True)

    print("\n===== 负价股清单（首次负价日升序） =====", flush=True)
    for _, r in neg_df.iterrows():
        print(f"  {r['code']}  首次负价 {r['首次负价日']}  末次 {r['末次负价日']}  "
              f"({r['负价根数']}/{r['总根数']}={r['负价占比%']}%)", flush=True)


if __name__ == "__main__":
    main()

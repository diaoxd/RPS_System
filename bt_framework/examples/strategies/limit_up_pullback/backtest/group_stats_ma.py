# -*- coding: utf-8 -*-
"""
锚点均线分组统计

按锚点日（limit_date 涨停日）的均线状态，把「买入」分类统计盈亏：
  位置分组（4组互斥）：
    A  close > MA20 且 close > MA60
    B  close > MA20 且 close < MA60
    C  close < MA20 且 close > MA60
    D  close < MA20 且 close < MA60
  趋势分组（2组独立，可重叠）：
    E  锚点日 MA20 < 前一日 MA20（MA20 下降）
    F  锚点日 MA60 < 前一日 MA60（MA60 下降）

口径：按买入聚合（一个买入算一笔，盈亏 = 该买入全部卖出 profit 之和）。

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/backtest/group_stats_ma.py
"""
import os

import pandas as pd

BASE = r"c:\tool\RPS市场分析系统\bt_framework"
TRADES = os.path.join(BASE, r"examples\strategies\limit_up_pullback\backtest\trades_all.pkl")
SIGNALS = os.path.join(BASE, r"examples\strategies\limit_up_pullback\signal\signals.pkl")
DAILY = os.path.join(BASE, r"data\stock_daily_enhanced.pkl")


def main():
    td = pd.read_pickle(TRADES)
    sig = pd.read_pickle(SIGNALS)
    daily = pd.read_pickle(DAILY)

    # signals: (code, signal, signal_time.date) -> limit_date
    sig = sig[["code", "signal", "signal_time", "limit_date"]].copy()
    sig["buy_date"] = pd.to_datetime(sig["signal_time"]).dt.normalize()
    sig_map = sig[["code", "signal", "buy_date", "limit_date"]].drop_duplicates()
    # 同一 (code,signal,buy_date) 可能命中多个 limit_date（同日两个涨停结构都触发信号），
    # 保留最早锚点，避免 join 膨胀导致 profit 重复计算
    sig_map = sig_map.sort_values("limit_date").drop_duplicates(["code", "signal", "buy_date"], keep="first")

    td = td.copy()
    td["buy_date_n"] = pd.to_datetime(td["buy_date"]).dt.normalize()

    merged = td.merge(
        sig_map,
        left_on=["code", "signal", "buy_date_n"],
        right_on=["code", "signal", "buy_date"],
        how="left", suffixes=("", "_sig"),
    )
    n_join = int(merged["limit_date"].notna().sum())
    print(f"交易 {len(td)} 笔，join 到 limit_date {n_join} 笔")

    # 锚点日均线状态：daily 算前一日 ma20/ma60
    daily2 = daily.sort_values(["code", "date"])
    daily2["ma20_prev"] = daily2.groupby("code")["ma20"].shift(1)
    daily2["ma60_prev"] = daily2.groupby("code")["ma60"].shift(1)
    anchor = daily2[["code", "date", "Close", "ma20", "ma60", "ma20_prev", "ma60_prev"]].rename(
        columns={"date": "limit_date"}
    )

    merged = merged.merge(anchor, on=["code", "limit_date"], how="left")

    # 位置分组（互斥）
    def pos_group(r):
        c, m20, m60 = r["Close"], r["ma20"], r["ma60"]
        if pd.isna(m20) or pd.isna(m60):
            return None
        if c > m20 and c > m60:
            return "A_close>MA20且>MA60"
        if c > m20 and c < m60:
            return "B_close>MA20且<MA60"
        if c < m20 and c > m60:
            return "C_close<MA20且>MA60"
        return "D_close<MA20且<MA60"

    merged["pos"] = merged.apply(pos_group, axis=1)
    merged["ma20_down"] = (merged["ma20"] < merged["ma20_prev"]) & merged["ma20_prev"].notna()
    merged["ma60_down"] = (merged["ma60"] < merged["ma60_prev"]) & merged["ma60_prev"].notna()

    # 按买入聚合（key = code + signal + buy_date）
    merged["buy_key"] = list(zip(merged["code"], merged["signal"], merged["buy_date"]))
    buy = (
        merged.groupby("buy_key")
        .agg(
            code=("code", "first"),
            signal=("signal", "first"),
            limit_date=("limit_date", "first"),
            pos=("pos", "first"),
            ma20_down=("ma20_down", "first"),
            ma60_down=("ma60_down", "first"),
            profit=("profit", "sum"),
        )
        .reset_index(drop=True)
    )
    print(f"按买入聚合后 {len(buy)} 笔")

    # 分组统计
    def stat(df):
        n = len(df)
        if n == 0:
            return None
        win = (df["profit"] > 0).sum()
        return {
            "笔数": n,
            "胜率": f"{win/n*100:.1f}%",
            "总盈亏(元)": round(df["profit"].sum(), 0),
            "笔均盈亏(元)": round(df["profit"].mean(), 0),
        }

    print("\n===== 位置分组（互斥，按买入）=====")
    for name in ["A_close>MA20且>MA60", "B_close>MA20且<MA60", "C_close<MA20且>MA60", "D_close<MA20且<MA60"]:
        sub = buy[buy["pos"] == name]
        s = stat(sub)
        if s:
            print(f"  {name:<22s} 笔数{s['笔数']:>5d}  胜率{s['胜率']:>7s}  总盈亏{s['总盈亏(元)']:>+12,.0f}  笔均{s['笔均盈亏(元)']:>+10,.0f}")

    print("\n===== 趋势分组（独立，可重叠，按买入）=====")
    for col, name in [("ma20_down", "MA20下降"), ("ma60_down", "MA60下降")]:
        sub = buy[buy[col]]
        s = stat(sub)
        if s:
            print(f"  {name:<8s} 笔数{s['笔数']:>5d}  胜率{s['胜率']:>7s}  总盈亏{s['总盈亏(元)']:>+12,.0f}  笔均{s['笔均盈亏(元)']:>+10,.0f}")

    # 信号×位置交叉
    print("\n===== 信号 × 位置 交叉（总盈亏）=====")
    cross = buy.groupby(["signal", "pos"]).agg(笔数=("profit", "size"), 总盈亏=("profit", "sum"), 胜率=("profit", lambda s: f"{(s>0).mean()*100:.1f}%"))
    print(cross.to_string())


if __name__ == "__main__":
    main()

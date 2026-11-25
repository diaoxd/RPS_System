# -*- coding: utf-8 -*-
"""
逐笔独立回测 —— 资金无限，每个信号独立买 6 万，一笔结束就记账。

输出 trades.pkl（兼容 trade_sim.py 结构，每段卖出一行），供
export_excel.py / export_limit_pullback_to_redis.py / export_limit_pullback_for_kline.py 复用。
同时按「买入点」分组打印逐笔口径的胜率/收益率。

买入价 = 信号成立那根 60 分钟 K 线收盘价。
卖出：止损 -5% 全仓 / 止盈 +10% 卖一半 / 剩余收盘破日线 MA5 清仓 / 到期平仓。

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/backtest/trade_sim_single.py [信号名,默认7.3.2]
"""
import os
import sys

import numpy as np
import pandas as pd

BASE = r"c:\tool\RPS市场分析系统\bt_framework"
SIGNALS = os.path.join(BASE, r"examples\strategies\limit_up_pullback\signal\signals.pkl")
DAILY = os.path.join(BASE, r"data\stock_daily_enhanced.pkl")
MIN60 = os.path.join(BASE, r"data\minute_60_qfq.pkl")
OUT = os.path.join(BASE, r"examples\strategies\limit_up_pullback\backtest\trades.pkl")

STOP_LOSS = 0.05
TAKE_PROFIT = 0.10
POS_AMT = 60000.0
FEE = 0.001


def net(buy_px, sell_px, shares):
    """一笔卖出的净盈亏 = 卖出净得 - 买入成本（双边手续费），与 trade_sim.py 一致"""
    return shares * sell_px * (1 - FEE) - shares * buy_px * (1 + FEE)


def simulate_one(code, signal_time, signal, gene, min60, daily_map):
    """一个信号的一笔独立回测，返回卖出记录列表（每段卖出一行），或 None。"""
    mdf = min60.get(code)
    if mdf is None:
        return None
    st = pd.Timestamp(signal_time)
    idx = mdf.index[mdf["dt"] == st].tolist()
    if not idx:
        return None
    cur = mdf.iloc[idx[0]]
    buy_price = float(cur["close"])
    buy_time = pd.Timestamp(cur["dt"])
    buy_date = buy_time.normalize()
    if not np.isfinite(buy_price) or buy_price <= 0:
        return None

    ddf = daily_map.get(code)
    if ddf is None:
        return None
    dpos = ddf.index[ddf["date"] == buy_date].tolist()
    if not dpos:
        return None
    start = dpos[0] + 1          # 买入日次日开始检查（当天日线Low含买入前时段，跳过）
    if start >= len(ddf):
        return None

    total_shares = POS_AMT / buy_price
    half = total_shares * 0.5
    remaining = total_shares
    sold_half = False
    sells = []

    def push(px, sh, reason, day):
        sells.append({
            "code": code, "signal": signal, "level": "60分钟", "gene": gene,
            "buy_date": buy_date, "buy_time": buy_time, "buy_price": round(buy_price, 3),
            "sell_date": day, "sell_price": round(float(px), 3),
            "sell_ratio": round(sh / total_shares, 3),
            "amount": POS_AMT, "profit": round(float(net(buy_price, px, sh)), 2),
            "hold_days": int((pd.Timestamp(day) - buy_date).days), "reason": reason,
        })

    for j in range(start, len(ddf)):
        row = ddf.iloc[j]
        day = row["date"]
        if row["Low"] <= buy_price * (1 - STOP_LOSS):
            push(buy_price * (1 - STOP_LOSS), remaining, "止损", day)
            remaining = 0.0
            break
        if not sold_half:
            if row["High"] >= buy_price * (1 + TAKE_PROFIT):
                push(buy_price * (1 + TAKE_PROFIT), half, "止盈50%", day)
                remaining -= half
                sold_half = True
                if row["Close"] < row["ma5"]:
                    push(float(row["Close"]), remaining, "破MA5清仓", day)
                    remaining = 0.0
                    break
        else:
            if row["Close"] < row["ma5"]:
                push(float(row["Close"]), remaining, "破MA5清仓", day)
                remaining = 0.0
                break

    if remaining > 0:
        last = ddf.iloc[-1]
        push(float(last["Close"]), remaining, "到期平仓", last["date"])
        remaining = 0.0

    return sells


def main():
    sig_name = sys.argv[1] if len(sys.argv) > 1 else "7.3.2"
    print("加载信号 + 日线 + 60分钟 ...", flush=True)
    sig = pd.read_pickle(SIGNALS)
    sig = sig[sig["level"] != "5分钟(做T)"]
    sig = sig[sig["signal"] == sig_name].reset_index(drop=True)
    print(f"  {sig_name} 信号 {len(sig)} 条", flush=True)

    daily = pd.read_pickle(DAILY)
    daily_map = {c: g.reset_index(drop=True) for c, g in daily.groupby("code")}
    del daily
    min60 = pd.read_pickle(MIN60)

    records = []
    for _, r in sig.iterrows():
        sells = simulate_one(r["code"], r["signal_time"], r["signal"], r.get("gene", ""), min60, daily_map)
        if sells:
            records.extend(sells)

    td = pd.DataFrame(records)
    td.to_pickle(OUT)

    # 逐笔口径统计：按 (code, buy_time) 分组，一笔净盈亏 = 组内所有卖出段 profit 之和
    g = td.groupby(["code", "buy_time"])["profit"].sum()
    win = (g > 0).sum()
    print(f"\n完成：卖出段 {len(td)} 条，逐笔（买入点）{len(g)} 笔", flush=True)
    print(f"  逐笔胜率 {win/len(g):.2%}（{win}/{len(g)}）", flush=True)
    print(f"  逐笔总盈亏 {g.sum():+,.0f} 元  平均每笔 {g.mean():+,.0f} 元（{g.mean()/POS_AMT:+.2%}）", flush=True)
    print(f"  已保存 → {OUT}（兼容 trade_sim 结构，供 Excel/Redis/kline 导出）", flush=True)


if __name__ == "__main__":
    main()

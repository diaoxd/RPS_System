# -*- coding: utf-8 -*-
"""
涨停回调·A组（锚点收盘 > MA20 且 > MA60）交易 → Redis

筛选口径：锚点日(limit_date) 收盘价 > MA20 且 > MA60 的买入，导出其全部交易明细。
（A 组 = 分组统计中「锚点已走成多头排列」的强势组，3858 笔买入，是主要亏损来源）

key:   bt_trade_pullback_a:{code6}        value = daily 数组 JSON
key:   bt_trade_pullback_a:stock_list     value = 所有 code6 的 JSON 列表

前端链路：/api/backtest-trades/{code6}?strategy=limit_up_pullback_a

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/backtest/export_a_group_to_redis.py
"""
import json
import os
from collections import defaultdict

import pandas as pd

PROJECT = r"c:\tool\RPS市场分析系统"
BACKTEST_DIR = os.path.join(PROJECT, r"bt_framework\examples\strategies\limit_up_pullback\backtest")
TRADES = os.path.join(BACKTEST_DIR, "trades_all.pkl")
SIGNALS = os.path.join(PROJECT, r"bt_framework\examples\strategies\limit_up_pullback\signal\signals.pkl")
DAILY = os.path.join(PROJECT, r"bt_framework\data\stock_daily_enhanced.pkl")
REDIS_PREFIX = "bt_trade_pullback_a"

SIGNAL_DESC = {
    "突破0.382": "A组·涨停结构回调突破0.382买入",
    "破下沿站上0.192": "A组·破下沿站上0.192买入",
}


def strip_code(code):
    """SZ300853 → 300853"""
    return code[2:] if code[:2] in ("SH", "SZ", "BJ") else code


def main():
    td = pd.read_pickle(TRADES)
    sig = pd.read_pickle(SIGNALS)
    daily = pd.read_pickle(DAILY)
    print(f"加载交易 {len(td)} 笔")

    # ① join limit_date（同一 (code,signal,buy_date) 命中多个锚点时保留最早，避免膨胀）
    sig = sig[["code", "signal", "signal_time", "limit_date"]].copy()
    sig["buy_date"] = pd.to_datetime(sig["signal_time"]).dt.normalize()
    sig_map = sig[["code", "signal", "buy_date", "limit_date"]].drop_duplicates()
    sig_map = sig_map.sort_values("limit_date").drop_duplicates(["code", "signal", "buy_date"], keep="first")

    td = td.copy()
    td["buy_date_n"] = pd.to_datetime(td["buy_date"]).dt.normalize()
    merged = td.merge(
        sig_map,
        left_on=["code", "signal", "buy_date_n"],
        right_on=["code", "signal", "buy_date"],
        how="left",
        suffixes=("", "_sig"),
    )

    # ② 锚点日 (limit_date) 的 close / ma20 / ma60
    anchor = daily[["code", "date", "Close", "ma20", "ma60"]].rename(columns={"date": "limit_date"})
    merged = merged.merge(anchor, on=["code", "limit_date"], how="left")

    # ③ A 组筛选：锚点收盘 > MA20 且 > MA60
    is_a = (merged["Close"] > merged["ma20"]) & (merged["Close"] > merged["ma60"])
    a_td = merged[is_a].copy()
    n_buy = a_td.groupby(["code", "signal", "buy_date"]).ngroups
    print(f"A组（锚点收盘>MA20且>MA60）：交易明细 {len(a_td)} 笔，买入 {n_buy} 次")

    # ④ 转 kline-web daily 格式（复用 export_limit_pullback_to_redis 口径）
    raw = defaultdict(list)
    for _, r in a_td.iterrows():
        code = strip_code(r["code"])
        buy_time = pd.Timestamp(r["buy_time"]).strftime("%Y-%m-%d %H:%M")
        sell_date = pd.Timestamp(r["sell_date"]).strftime("%Y-%m-%d")
        buy_price = float(r["buy_price"])
        sell_price = float(r["sell_price"])
        signal = r["signal"]
        sell_ratio = float(r["sell_ratio"])
        amount = float(r["amount"])
        profit = float(r["profit"])
        hold_days = int(r["hold_days"])
        reason = r["reason"]

        total_shares = amount / buy_price
        matched_shares = total_shares * sell_ratio
        pnl_pct = profit / (amount * sell_ratio) * 100 if sell_ratio > 0 else 0.0

        raw[code].append({
            "buy_key": (buy_time, buy_price, signal),
            "buy_time": buy_time, "buy_price": buy_price, "signal": signal,
            "sell_date": sell_date, "sell_price": sell_price, "reason": reason,
            "sell_ratio": sell_ratio, "pnl_pct": pnl_pct, "hold_days": hold_days,
            "total_shares": total_shares, "matched_shares": matched_shares,
        })

    trades_by_code = {}
    for code, rows in raw.items():
        buy_groups = defaultdict(list)
        for r in rows:
            buy_groups[r["buy_key"]].append(r)

        daily_arr = []
        for buy_key, group in buy_groups.items():
            buy_time, buy_price, signal = buy_key
            first = group[0]
            daily_arr.append({
                "date": buy_time, "price": buy_price, "type": "buy",
                "sub_type": "buy", "reason": SIGNAL_DESC.get(signal, signal),
                "total_shares": round(first["total_shares"]),
            })
            for r in group:
                daily_arr.append({
                    "date": r["sell_date"], "price": r["sell_price"], "type": "sell",
                    "sub_type": "sub" if r["reason"] == "止盈50%" else "sell",
                    "reason": r["reason"],
                    "pnl_pct": round(r["pnl_pct"], 2),
                    "hold_days": r["hold_days"],
                    "matched_shares": round(r["matched_shares"]),
                    "buy_date": buy_time, "buy_price": buy_price,
                })
        daily_arr.sort(key=lambda x: (x["date"], 0 if x["type"] == "buy" else 1))
        trades_by_code[code] = daily_arr

    # ⑤ 写 Redis
    try:
        import redis
        r = redis.Redis(host="127.0.0.1", port=6379, db=0, decode_responses=True)
        r.ping()
    except Exception as e:
        print(f"[Redis] 连接失败: {e}")
        return

    old_keys = r.keys(f"{REDIS_PREFIX}:*")
    if old_keys:
        r.delete(*old_keys)

    for code, daily_arr in trades_by_code.items():
        r.set(f"{REDIS_PREFIX}:{code}", json.dumps(daily_arr, ensure_ascii=False))

    all_codes = sorted(trades_by_code.keys())
    r.set(f"{REDIS_PREFIX}:stock_list", json.dumps(all_codes, ensure_ascii=False))

    # 验证
    verify = json.loads(r.get(f"{REDIS_PREFIX}:stock_list") or "[]")
    print(f"Redis 写入完成: {len(all_codes)} 只股票, 交易明细 {len(a_td)} 笔")
    print(f"  key 前缀: {REDIS_PREFIX}:{{code6}}")
    print(f"  stock_list 实际长度: {len(verify)}")


if __name__ == "__main__":
    main()

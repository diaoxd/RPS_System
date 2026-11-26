# -*- coding: utf-8 -*-
"""
涨停回调模型回测交易 → Redis

读 trades.pkl（阶段3产出），转成 kline-web 消费的 daily 数组格式写入 Redis：
  key:   bt_trade_pullback:{code6}         value = daily 数组 JSON
  key:   bt_trade_pullback:stock_list      value = 所有 code6 的 JSON 列表

前端链路：/api/backtest-trades/{code6}?strategy=limit_up_pullback → 读本 key

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/backtest/export_limit_pullback_to_redis.py
"""
import json
import os
import sys
from collections import defaultdict

import pandas as pd

PROJECT = r"c:\tool\RPS市场分析系统"
BACKTEST_DIR = os.path.join(PROJECT, r"bt_framework\examples\strategies\limit_up_pullback\backtest")
DEFAULT_TRADES = os.path.join(BACKTEST_DIR, "trades_all.pkl")

# 版本号：v1=全信号, v2=只跑7.3 ...（默认 v1）
VERSION = sys.argv[1] if len(sys.argv) > 1 else "v1"
# 可选：指定 trades 文件（相对 BACKTEST_DIR 或绝对路径），默认 trades.pkl
TRADES = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_TRADES
if not os.path.isabs(TRADES):
    TRADES = os.path.join(BACKTEST_DIR, TRADES)
REDIS_PREFIX = f"bt_trade_pullback_{VERSION}"

SIGNAL_DESC = {
    "7.1": "7.1 MACD金叉+MA20>MA60+MA60↑",
    "7.1.1": "7.1.1 MA5上穿MA20(MA20>MA60)",
    "7.2": "7.2 RSI进43-57+SKDJ金叉",
    "7.3.1": "7.3.1 MA5金叉MA10(价<MA60)",
    "7.3.2": "7.3.2 MA5金叉MA10(价∈MA60~20)",
    "7.3.3": "7.3.3 MA5金叉MA10(价>MA20)",
    "7.4": "7.4 EXP12金叉EXP50",
    "日线": "日线站上MA5+放量",
    "突破0.382": "涨停结构回调突破0.382买入",
    "破下沿站上0.192": "破下沿站上0.192买入",
    "SKDJ金叉": "低位SKDJ金叉买入(K<50)",
}


def strip_code(code):
    """SZ300853 → 300853"""
    return code[2:] if code[:2] in ("SH", "SZ", "BJ") else code


def main():
    td = pd.read_pickle(TRADES)
    print(f"加载交易 {len(td)} 笔")

    # 按 (buy_time, buy_price, signal) 分组：同一买入点可有多笔卖出（止盈50% + 破MA5清仓）
    raw = defaultdict(list)
    for _, r in td.iterrows():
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
            "total_shares": total_shares, "matched_shares": matched_shares, "profit": profit,
        })

    trades_by_code = {}
    for code, rows in raw.items():
        buy_groups = defaultdict(list)
        for r in rows:
            buy_groups[r["buy_key"]].append(r)

        daily = []
        for buy_key, group in buy_groups.items():
            buy_time, buy_price, signal = buy_key
            first = group[0]
            buy_total_pnl = sum(r["profit"] for r in group)   # 该次买入的最终总盈亏
            daily.append({
                "date": buy_time, "price": buy_price, "type": "buy",
                "sub_type": "buy", "reason": SIGNAL_DESC.get(signal, signal),
                "total_shares": round(first["total_shares"]),
                "buy_pnl": round(buy_total_pnl, 0), "buy_win": buy_total_pnl > 0,
            })
            for r in group:
                daily.append({
                    "date": r["sell_date"], "price": r["sell_price"], "type": "sell",
                    "sub_type": "sub" if r["reason"] in ("止盈50%", "定额止盈+10%", "定额止盈+20%", "回落减半") else "sell",
                    "reason": r["reason"],
                    "pnl_pct": round(r["pnl_pct"], 2),
                    "hold_days": r["hold_days"],
                    "matched_shares": round(r["matched_shares"]),
                    "buy_date": buy_time, "buy_price": buy_price,
                })
        daily.sort(key=lambda x: (x["date"], 0 if x["type"] == "buy" else 1))
        trades_by_code[code] = daily

    # 写 Redis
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

    for code, daily in trades_by_code.items():
        r.set(f"{REDIS_PREFIX}:{code}", json.dumps(daily, ensure_ascii=False))

    all_codes = sorted(trades_by_code.keys())
    r.set(f"{REDIS_PREFIX}:stock_list", json.dumps(all_codes, ensure_ascii=False))

    print(f"Redis 写入完成: {len(all_codes)} 只股票, 交易 {len(td)} 笔")
    print(f"  key 前缀: {REDIS_PREFIX}:{{code6}}")
    print(f"  stock_list: {REDIS_PREFIX}:stock_list")


if __name__ == "__main__":
    main()

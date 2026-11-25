# -*- coding: utf-8 -*-
"""
涨停回调·15分钟MA20金叉MA60 回测交易 → Redis

读 trades_ma2060.pkl（基线回测产出），转成 kline-web 消费的 daily 数组格式写 Redis：
  key:   bt_trade_ma2060:{code6}       value = daily 数组 JSON
  key:   bt_trade_ma2060:stock_list    value = 所有 code6 的 JSON 列表

关键：买卖都用分钟时间戳 "YYYY-MM-DD HH:MM" —— 日线图按日期部分映射到当天，
      15分钟图精确匹配到分钟K线，实现「日线/分钟都自动定位到买卖标记」。

前端链路：/api/backtest-trades/{code6}?strategy=ma2060 → 读本 key

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/backtest/export_ma2060_to_redis.py
"""
import json
import os
from collections import defaultdict

import pandas as pd

PROJECT = r"c:\tool\RPS市场分析系统"
TRADES = os.path.join(PROJECT, r"bt_framework\examples\strategies\limit_up_pullback\backtest\trades_ma2060.pkl")
REDIS_PREFIX = "bt_trade_ma2060"
POS_PER = 30000  # 每只固定仓位，用于算 pnl_pct

TIER_CN = {"deep": "深回调", "mid": "中回调", "shallow": "浅回调"}
GENE_CN = {"single": "单板", "double": "连板"}


def strip_code(code):
    """SH600888 → 600888"""
    return code[2:] if code[:2] in ("SH", "SZ", "BJ") else code


def fmt_min(dt):
    """Timestamp → 'YYYY-MM-DD HH:MM'"""
    return pd.Timestamp(dt).strftime("%Y-%m-%d %H:%M")


def main():
    td = pd.read_pickle(TRADES)
    print(f"加载交易 {len(td)} 笔")

    trades_by_code = defaultdict(list)
    for _, r in td.iterrows():
        code = strip_code(r["code"])
        buy_dt = fmt_min(r["buy_dt"])
        sell_dt = fmt_min(r["sell_dt"])
        buy_price = float(r["buy_price"])
        sell_price = float(r["sell_price"])
        reason = r["reason"]
        pnl_pct = round(float(r["profit"]) / POS_PER * 100, 2)
        hold_days = int(r["hold_days"])
        tier_cn = TIER_CN.get(r["tier"], r["tier"])
        gene_cn = GENE_CN.get(r["gene"], r["gene"])

        trades_by_code[code].append({
            "date": buy_dt, "price": buy_price, "type": "buy", "sub_type": "buy",
            "reason": f"15分钟MA20金叉MA60·{tier_cn}·{gene_cn}",
        })
        trades_by_code[code].append({
            "date": sell_dt, "price": sell_price, "type": "sell", "sub_type": "sell",
            "reason": "死叉卖出" if reason == "死叉" else "止损-5%",
            "pnl_pct": pnl_pct, "hold_days": hold_days,
            "buy_date": buy_dt, "buy_price": buy_price,
        })

    # 每只按 (日期, 买入在前) 排序
    for code in trades_by_code:
        trades_by_code[code].sort(key=lambda x: (x["date"], 0 if x["type"] == "buy" else 1))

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

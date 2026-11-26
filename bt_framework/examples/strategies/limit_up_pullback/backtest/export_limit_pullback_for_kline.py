# -*- coding: utf-8 -*-
"""
涨停回调模型回测交易 → kline-web 展示数据

读 trades.pkl（阶段3产出），转成 kline-web 的 BACKTEST_TRADES 格式：
  {code: {daily: [{date, price, type, sub_type, reason, pnl_pct, hold_days, ...}]}}

输出：
  backtest-trades.js       — 全局变量 BACKTEST_TRADES
  backtest-trades.json     — 备用
  strategy-b-stocks.js     — 自选股列表
  刷新 index.html ?v= 版本号（防浏览器缓存）

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/backtest/export_limit_pullback_for_kline.py
"""
import json
import os
import re
from collections import defaultdict
from datetime import datetime

import pandas as pd

PROJECT = r"c:\tool\RPS市场分析系统"
TRADES = os.path.join(PROJECT, r"bt_framework\examples\strategies\limit_up_pullback\backtest\trades_all.pkl")
OUT_JS = os.path.join(PROJECT, r"回测\display\kline-web\js\data\backtest-trades.js")
OUT_JSON = os.path.join(PROJECT, r"回测\display\kline-web\js\data\backtest-trades.json")
OUT_STOCKS = os.path.join(PROJECT, r"回测\display\kline-web\js\data\strategy-b-stocks.js")
STOCK_NAMES = os.path.join(PROJECT, r"回测\display\kline-web\js\data\stock-name-dictionary.js")
INDEX_HTML = os.path.join(PROJECT, r"回测\display\kline-web\index.html")

# 买入信号 → 中文描述（前端标签第3行显示）
SIGNAL_DESC = {
    "7.1": "7.1 MACD金叉+MA20>MA60+MA60↑",
    "7.1.1": "7.1.1 MA5上穿MA20(MA20>MA60)",
    "7.2": "7.2 RSI进43-57+SKDJ金叉",
    "7.3.1": "7.3.1 MA5金叉MA10(价<MA60)",
    "7.3.2": "7.3.2 MA5金叉MA10(价∈MA60~20)",
    "7.3.3": "7.3.3 MA5金叉MA10(价>MA20)",
    "7.4": "7.4 EXP12金叉EXP50",
    "日线": "日线站上MA5+放量",
}


def strip_code(code):
    """SH600888 → 600888"""
    return code[2:] if code[:2] in ("SH", "SZ", "BJ") else code


def main():
    td = pd.read_pickle(TRADES)
    print(f"加载交易 {len(td)} 笔")

    # 按 (buy_date, buy_price, signal) 分组：同一买入点可有多笔卖出（止盈50% + 破MA5清仓）
    raw = defaultdict(list)
    for _, r in td.iterrows():
        code = strip_code(r["code"])
        buy_date = pd.Timestamp(r["buy_date"]).strftime("%Y-%m-%d")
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
        # 收益率 = 盈亏 / 卖出部分对应成本（止盈50%时按半仓成本算）
        pnl_pct = profit / (amount * sell_ratio) * 100 if sell_ratio > 0 else 0.0

        raw[code].append({
            "buy_key": (buy_time, buy_price, signal),
            "buy_date": buy_date, "buy_time": buy_time, "buy_price": buy_price, "signal": signal,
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
                    "sub_type": "sub" if r["reason"] == "止盈50%" else "sell",
                    "reason": r["reason"],
                    "pnl_pct": round(r["pnl_pct"], 2),
                    "hold_days": r["hold_days"],
                    "matched_shares": round(r["matched_shares"]),
                    "buy_date": buy_time, "buy_price": buy_price,
                })
        daily.sort(key=lambda x: (x["date"], 0 if x["type"] == "buy" else 1))
        trades_by_code[code] = {"daily": daily}

    print(f"涉及 {len(trades_by_code)} 只股票")

    # 导出 JS
    js = (
        "// 自动生成，请勿手动编辑\n"
        "// 来源: 涨停回调模型 trades.pkl\n"
        "// 策略: 涨停回调（涨停基因→回调缩量→分钟金叉买入）\n"
        f"// 交易: {len(td)} 笔, 股票: {len(trades_by_code)} 只\n"
        "var BACKTEST_TRADES = " + json.dumps(trades_by_code, ensure_ascii=False, indent=2) + ";\n"
    )
    with open(OUT_JS, "w", encoding="utf-8") as f:
        f.write(js)
    print(f"JS 已导出: {OUT_JS} ({os.path.getsize(OUT_JS)} bytes)")

    # 导出 JSON
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(trades_by_code, f, ensure_ascii=False, indent=2)
    print(f"JSON 已导出: {OUT_JSON}")

    # 自选股列表
    names = {}
    if os.path.exists(STOCK_NAMES):
        with open(STOCK_NAMES, "r", encoding="utf-8") as f:
            for m in re.finditer(r"'(\d+)':\s*'([^']*)'", f.read()):
                names[m.group(1)] = m.group(2)
    stocks = [{"code": c, "name": names.get(c, "")} for c in sorted(trades_by_code.keys())]
    stock_js = (
        "// 自选股列表 (由 export_limit_pullback_for_kline.py 自动生成)\n"
        f"// 股票: {len(stocks)} 只\n"
        "(function() {\n"
        "  var s = " + json.dumps(stocks, ensure_ascii=False) + ";\n"
        '  localStorage.setItem("stockList", JSON.stringify(s));\n'
        '  console.log("自选股已更新: " + s.length + " 只回测股票");\n'
        "})();\n"
    )
    with open(OUT_STOCKS, "w", encoding="utf-8") as f:
        f.write(stock_js)
    print(f"自选股列表已导出: {OUT_STOCKS} ({len(stocks)} 只)")

    # 刷新缓存版本号
    if os.path.exists(INDEX_HTML):
        ts = datetime.now().strftime("%Y%m%d%H%M%S")
        with open(INDEX_HTML, "r", encoding="utf-8") as f:
            html = f.read()
        new_html, n = re.subn(
            r'backtest-trades\.js\?v=[^"\']*', f'backtest-trades.js?v={ts}', html
        )
        if n > 0:
            with open(INDEX_HTML, "w", encoding="utf-8") as f:
                f.write(new_html)
            print(f"浏览器缓存版本号已更新: v={ts}")


if __name__ == "__main__":
    main()

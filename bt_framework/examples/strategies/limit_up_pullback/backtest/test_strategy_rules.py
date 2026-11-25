# -*- coding: utf-8 -*-
"""V10 策略规则单元测试：验证止盈/止损/锚点MA20过滤的关键边界（不跑全量）。"""
import importlib.util
import os
import sys

import pandas as pd

BASE = r"c:\tool\RPS市场分析系统"
BACKTEST = os.path.join(BASE, r"bt_framework\examples\strategies\limit_up_pullback\backtest")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ts = _load("trade_sim", os.path.join(BACKTEST, "trade_sim.py"))
sel = _load("select_stocks", os.path.join(BASE, r"bt_framework\examples\strategies\limit_up_pullback\select\select_stocks.py"))

passed = 0
failed = 0


def check(name, cond):
    global passed, failed
    if cond:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}")


def make_row(high=11.0, low=9.6, close=10.5, ma5=10.0, blue=0):
    return pd.Series({"High": high, "Low": low, "Close": close, "ma5": ma5, "weekly_blue_metal": blue})


def make_pos(buy_price=10.0, amount=100000.0, shares=10000.0, highest=10.5, tp_done=None, high3=None):
    return {"buy_price": buy_price, "amount": amount, "shares": shares, "total_shares": shares,
            "highest": highest, "tp_done": set(tp_done or []), "high3": high3 or []}


print("== 1. 硬止损 ==")
pos = make_pos()
sh, p, r = ts.check_position(pos, make_row(low=9.4))
check("跌破-5%全仓止损", sh == 10000 and abs(p - 9.5) < 1e-9 and r == "止损")

print("== 2. 蓝柱清仓 ==")
pos = make_pos()
sh, p, r = ts.check_position(pos, make_row(blue=1, close=10.8))
check("蓝柱全仓清仓", sh == 10000 and r == "蓝柱清仓")

print("== 3. 定额止盈 ==")
pos = make_pos(highest=11.0)
sh, p, r = ts.check_position(pos, make_row(close=11.0))
check("+10%卖成本5%(5000/11≈454→400股)", sh == 400 and r == "定额止盈+10%")

pos = make_pos(highest=12.0, tp_done=[0.10])
sh, p, r = ts.check_position(pos, make_row(close=12.0))
check("+20%卖成本10%(10000/12≈833→800股)", sh == 800 and r == "定额止盈+20%")

pos = make_pos(highest=11.0, tp_done=[0.10])
sh, p, r = ts.check_position(pos, make_row(close=11.0))
check("+10%档已触发不再卖", sh == 0)

print("== 4. 回落减半 ==")
pos = make_pos(highest=10.5, high3=[11.0])
sh, p, r = ts.check_position(pos, make_row(close=10.3, ma5=10.0))
check("获利中回落>5%且>MA5卖一半", sh == 5000 and r == "回落减半")

pos = make_pos(highest=10.5, high3=[11.0])
sh, p, r = ts.check_position(pos, make_row(close=9.8, ma5=10.0))
check("破MA5不触发回落减半", sh == 0)

print("== 5. 锚点MA20过滤 ==")
d1 = pd.DataFrame({"Close": [10.0, 10.5], "ma20": [9.5, 9.6], "ma20_prev": [9.4, 9.5]})
check("close>MA20且MA20向上→通过", bool(sel.check_ma20_up(d1, 1)))
d2 = pd.DataFrame({"Close": [10.0, 9.4], "ma20": [9.5, 9.6], "ma20_prev": [9.4, 9.5]})
check("close<MA20→剔除", not sel.check_ma20_up(d2, 1))
d3 = pd.DataFrame({"Close": [10.0, 10.5], "ma20": [9.5, 9.4], "ma20_prev": [9.4, 9.5]})
check("MA20向下→剔除", not sel.check_ma20_up(d3, 1))

print(f"\n结果: {passed} PASS, {failed} FAIL")
sys.exit(1 if failed else 0)

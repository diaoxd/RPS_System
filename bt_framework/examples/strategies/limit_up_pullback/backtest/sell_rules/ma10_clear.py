# -*- coding: utf-8 -*-
"""破MA10清仓卖出规则：破MA10清仓 + 再买回 + 破MA5减半

规则：
  ① 硬止损：收盘 ≤ 买价×(1-5%) → 全清（收盘确认）
  ② 蓝柱止损：周线蓝柱，收盘 < max(周MA5, 蓝柱周收盘) → 全清
  ④ 回落/破位：破MA10 → 清仓；破MA5(未破MA10) → 减半；获利中回落≥5%且未破MA5 → 减半
  ③ 定额止盈：浮盈 +10% 卖成本5%、+20% 卖成本10%（各一次）
  ⑤ 跌破MA20清仓：锚点后 WIN_DAYS 个交易日内收盘<MA20 → 全清
  ⑤' 再买回（主循环 HAS_REBUY 逻辑）：破MA10清仓后，
     收盘站上MA10 且（开盘价>清仓日MA10 或 MA10>清仓日MA10）→ 买回累计卖出量一半（只买1次）
"""
import pandas as pd

NAME = "破MA10清仓"
CLEAR_REASONS = ("止损", "蓝柱止损", "破MA10清仓", "跌破MA20清仓")
HAS_REBUY = True
REBUY_REASON = "破MA10清仓"

STOP_LOSS = 0.05
PULLBACK_DROP = 0.05
PROFIT_TAKE_TIERS = [(0.10, 0.05), (0.20, 0.10)]


def init_fields():
    return {"tp_done": set(), "half_ma5_done": False, "half_pullback_done": False}


def check_position(pos, row, day):
    """返回 (卖出股数, 卖出价, 原因) 或 (0, None, None)。股数取整到100股(手)。"""
    buy_price = pos["buy_price"]
    cost_amount = pos["amount"]
    cur_shares = pos["shares"]
    close = float(row["Close"])

    # ① 硬止损：收盘价跌破买价×(1-5%) → 全清（按收盘确认，不用盘中最低价）
    if close <= buy_price * (1 - STOP_LOSS):
        return cur_shares, close, "止损"

    # ② 蓝柱止损：周线蓝柱出现时，止损线=max(周MA5, 蓝柱周收盘价)，收盘跌破 → 全清
    if int(row.get("weekly_blue_metal", 0)) == 1:
        w5 = row.get("week_ma5"); wc = row.get("week_close")
        if not pd.isna(w5) and not pd.isna(wc):
            if close < max(w5, wc):
                return cur_shares, close, "蓝柱止损"

    # ④ 回落/破位：破MA10 → 清仓；破MA5(未破MA10) → 减半；获利中回落≥5%且未破MA5 → 减半
    ma5 = row.get("ma5")
    ma10 = row.get("ma10")
    highs = pos.get("high3") or [float(row["High"])]
    high3 = max(highs)
    pullback = close < high3 * (1 - PULLBACK_DROP)   # 回落≥5%
    below_ma5 = not pd.isna(ma5) and close < ma5
    below_ma10 = not pd.isna(ma10) and close < ma10
    if below_ma10:
        return cur_shares, close, "破MA10清仓"
    if below_ma5 and not pos.get("half_ma5_done"):
        half = int(cur_shares // 2 // 100) * 100
        if half > 0:
            pos["half_ma5_done"] = True
            return half, close, "破MA5减半"
    if buy_price < close and pullback and not pos.get("half_pullback_done"):
        half = int(cur_shares // 2 // 100) * 100
        if half > 0:
            pos["half_pullback_done"] = True
            return half, close, "回落减半"

    # ③ 定额止盈（当前收盘价判档：+10%卖成本5%、+20%卖成本10%，各档一次）
    gain = close / buy_price - 1
    for tier_gain, tier_pct in PROFIT_TAKE_TIERS:
        if tier_gain in pos["tp_done"]:
            continue
        if gain >= tier_gain - 1e-9:
            pos["tp_done"].add(tier_gain)
            sell_amount = cost_amount * tier_pct
            sell_shares = int(sell_amount / close // 100) * 100
            sell_shares = min(sell_shares, cur_shares)
            if sell_shares > 0:
                return sell_shares, close, f"定额止盈+{int(tier_gain*100)}%"

    # ⑤ 跌破MA20清仓：锚点后 WIN_DAYS 个交易日内，收盘<MA20 → 全清
    deadline = pos.get("ma20_deadline")
    if deadline is not None and day <= deadline:
        ma20 = row.get("ma20")
        if not pd.isna(ma20) and close < ma20:
            return cur_shares, close, "跌破MA20清仓"

    return 0, None, None

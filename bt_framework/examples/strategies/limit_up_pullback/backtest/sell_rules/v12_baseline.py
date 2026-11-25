# -*- coding: utf-8 -*-
"""V12 基线卖出规则：破MA5清仓双锁 + 定额止盈

规则：
  ① 硬止损：收盘 ≤ 买价×(1-5%) → 全清（收盘确认）
  ② 蓝柱止损：周线蓝柱，收盘 < max(周MA5, 蓝柱周收盘) → 全清
  ④ 回落/破位（双锁，仅获利中）：破MA5+回落且MA20<MA60 → 破MA5清仓；
     破MA5 → 减半(half_ma5_done)；回落≥5% → 减半(half_pullback_done)
  ③ 定额止盈：浮盈 +10% 卖成本5%、+20% 卖成本10%（各一次）
  ⑤ 跌破MA20清仓：锚点后 WIN_DAYS 个交易日内收盘<MA20 → 全清
"""
import pandas as pd

NAME = "V12基线"
CLEAR_REASONS = ("止损", "蓝柱止损", "破MA5清仓", "跌破MA20清仓")
HAS_REBUY = False
REBUY_REASON = ""

STOP_LOSS = 0.05          # 硬止损5%
PULLBACK_DROP = 0.05      # 回落减半：收盘 < 近3日最高价×(1-5%)
PROFIT_TAKE_TIERS = [(0.10, 0.05), (0.20, 0.10)]  # 定额止盈：(浮盈阈值, 卖成本比例)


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

    # ④ 回落/破位（V12双锁，仅获利中生效）：破MA5+回落且MA20<MA60 → 破MA5清仓；破MA5 → 减半；回落≥5% → 减半
    if buy_price < close:
        ma5 = row.get("ma5")
        ma20 = row.get("ma20")
        ma60 = row.get("ma60")
        highs = pos.get("high3") or [float(row["High"])]
        high3 = max(highs)
        pullback = close < high3 * (1 - PULLBACK_DROP)   # 回落≥5%
        below_ma5 = not pd.isna(ma5) and close < ma5
        if below_ma5 and pullback:
            if not pd.isna(ma20) and not pd.isna(ma60) and ma20 < ma60:
                return cur_shares, close, "破MA5清仓"
            if not pos.get("half_ma5_done"):
                half = int(cur_shares // 2 // 100) * 100
                if half > 0:
                    pos["half_ma5_done"] = True
                    return half, close, "回落减半"
        elif below_ma5:
            if not pos.get("half_ma5_done"):
                half = int(cur_shares // 2 // 100) * 100
                if half > 0:
                    pos["half_ma5_done"] = True
                    return half, close, "回落减半"
        elif pullback:
            if not pos.get("half_pullback_done"):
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

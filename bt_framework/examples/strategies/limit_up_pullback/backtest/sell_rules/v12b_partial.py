# -*- coding: utf-8 -*-
"""方案B 卖出规则：锁利卖1/3 + 8%回撤跟踪（分批落袋 + 宽止损）

规则：
  ① 硬止损：收盘 ≤ 买价×(1-5%) → 全清；锁利后止损线抬到买价（保本）
  ② 蓝柱止损：周线蓝柱，收盘 < max(周MA5, 蓝柱周收盘) → 全清
  ④ 回落/破位（V12双锁，仅获利中）：破MA5+回落且MA20<MA60 → 破MA5清仓；
     破MA5 → 减半(half_ma5_done)；回落≥5% → 减半(half_pullback_done)
  ③ 方案B止盈：收盘浮盈≥10% → 锁利卖1/3（仅一次）；锁利后盘中Low ≤ 最高价×(1-8%) → 全清剩余
  ⑤ 跌破MA20清仓：锚点后 WIN_DAYS 个交易日内收盘<MA20 → 全清
"""
import pandas as pd

NAME = "方案B（锁利+8%回撤跟踪）"
CLEAR_REASONS = ("止损", "蓝柱止损", "破MA5清仓", "8%回撤跟踪", "跌破MA20清仓")
HAS_REBUY = False
REBUY_REASON = ""

STOP_LOSS = 0.05
PULLBACK_DROP = 0.05
LOCK_GAIN = 0.10      # 锁利触发：收盘浮盈≥10%
TRAIL_DROP = 0.08     # 跟踪止盈：最高价回撤8%
LOCK_RATIO = 3        # 锁利卖出比例：卖当前股数的 1/3


def init_fields():
    return {"tp_locked": False, "half_ma5_done": False, "half_pullback_done": False}


def check_position(pos, row, day):
    """返回 (卖出股数, 卖出价, 原因) 或 (0, None, None)。股数取整到100股(手)。"""
    buy_price = pos["buy_price"]
    cur_shares = pos["shares"]
    close = float(row["Close"])
    low = float(row["Low"])
    open_ = float(row["Open"])

    # ① 硬止损：收盘价跌破止损线 → 全清（按收盘确认）。锁利后止损线抬到买价(保本)
    stop_line = buy_price * (1 - STOP_LOSS)
    if pos.get("tp_locked"):
        stop_line = buy_price
    if close <= stop_line:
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

    # ③ 方案B止盈：锁利(收盘浮盈≥10%卖1/3，仅一次) + 8%回撤跟踪(盘中Low跌破全清剩余)
    if not pos.get("tp_locked") and close >= buy_price * (1 + LOCK_GAIN):
        pos["tp_locked"] = True
        lock_shares = int(cur_shares // LOCK_RATIO // 100) * 100
        if lock_shares > 0:
            return lock_shares, close, "锁利卖1/3"
    if pos.get("tp_locked"):
        trail_line = pos["highest"] * (1 - TRAIL_DROP)
        if low <= trail_line:
            sell_px = min(open_, trail_line)   # 低开滑点：开盘价低于止盈线则按开盘价成交
            return cur_shares, sell_px, "8%回撤跟踪"

    # ⑤ 跌破MA20清仓：锚点后 WIN_DAYS 个交易日内，收盘<MA20 → 全清
    deadline = pos.get("ma20_deadline")
    if deadline is not None and day <= deadline:
        ma20 = row.get("ma20")
        if not pd.isna(ma20) and close < ma20:
            return cur_shares, close, "跌破MA20清仓"

    return 0, None, None

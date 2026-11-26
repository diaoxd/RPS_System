# -*- coding: utf-8 -*-
"""V12c 卖出规则：V12基线 + 周线长上影线提前清仓

规则（在 V12 基线之上新增，优先于蓝柱止损）：
  ⑥ 周线长上影线：到该周最后一个交易日（周末）收盘，若上影线（周最高-周收盘）相对周开盘价（起涨点）> 20%，
     即 (week_high - week_close) / week_open > 20% → 全清（早于蓝柱止损，防止冲高回落拖到蓝柱才走）
其余规则继承 V12 基线（硬止损/蓝柱止损/回落破位双锁/定额止盈/跌破MA20清仓）。
"""
import pandas as pd
import sell_rules.v12_baseline as base

NAME = "V12c长上影"
CLEAR_REASONS = tuple(set(base.CLEAR_REASONS) | {"长上影线"})
HAS_REBUY = base.HAS_REBUY
REBUY_REASON = base.REBUY_REASON

UPPER_SHADOW_THRESHOLD = 0.20   # 周线长上影：(周最高-周收盘)/周开盘 > 20% → 清仓


def init_fields():
    return base.init_fields()


def check_position(pos, row, day):
    """先判长上影线，再落到 V12 基线。"""
    cur_shares = pos["shares"]
    close = float(row["Close"])

    # ⑥ 周线长上影线：周末收盘，(周最高-周收盘)/周开盘 > 20% → 全清（早于蓝柱止损）
    if int(row.get("is_week_end", 0)) == 1:
        w_open = row.get("week_open")
        w_high = row.get("week_high")
        w_close = row.get("week_close")
        if not pd.isna(w_open) and not pd.isna(w_high) and not pd.isna(w_close) and w_open > 0:
            if (w_high - w_close) / w_open > UPPER_SHADOW_THRESHOLD:
                return cur_shares, close, "长上影线"

    return base.check_position(pos, row, day)

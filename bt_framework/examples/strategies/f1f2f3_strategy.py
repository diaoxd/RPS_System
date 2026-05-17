# -*- coding: utf-8 -*-
"""
F1+F2+F3 三因子策略（V3 优化版）。

买入条件（三者同时满足）：
  F1 严格多头排列: MA5>MA10>MA20>MA60，且四条均线斜率均>0（四线开花）
  F2 涨停基因:    近20天内 max(close/prev_close) >= 1.098
  F3 上穿MA5:     CROSS(C,MA5)，且买入时MA5斜率>=0（当天即买，无次日补买）

卖出条件（多层）：
  1. signal:   收盘价跌破PROT_ADJ移动止盈线（让利修正_日线）
  2. stop_loss: -10%固定止损
  3. profit_lock_10pct: 浮盈曾≥10%且盘中触及10%利润线 → 保10%
  4. profit_lock_5pct:  浮盈曾≥5%且PROT_ADJ利润不足5% → 保5%
  5. prot_adj_10pct:    浮盈曾≥10%且PROT_ADJ高于10%线后跌破 → 更大获利

风控止损: 由引擎处理

每只股票只在买入信号首次触发时买入，持有期间不重复买入。
"""

import numpy as np
import pandas as pd
from MyTT import MA, REF, HHV, COUNT

from bt_framework.base import BaseStrategy


class F1F2F3Strategy(BaseStrategy):
    """F1(严格多头排列) + F2(涨停基因) + F3(CROSS MA5)"""

    def __init__(
        self,
        ma_short=5,
        ma_mid=10,
        ma_long=20,
        ma_xlong=60,
        zt_lookback=20,
        zt_threshold=1.098,
        sell_mode="ma5",  # "ma5" = 跌破MA5, "prot_adj" = PROT_ADJ移动止盈
        use_flash_crash=False,  # 四天跌5%急跌（默认关闭，由分层利润保护替代）
    ):
        self._ms = ma_short
        self._mm = ma_mid
        self._ml = ma_long
        self._mx = ma_xlong
        self._zl = zt_lookback
        self._zt = zt_threshold
        self._sell_mode = sell_mode
        self._use_flash_crash = use_flash_crash

    @property
    def name(self):
        base = (
            f"F1F2F3(四线开花MA5>MA10>MA20>MA60全向上"
            f"+涨停{self._zl}日+CROSS(C,MA{self._ms}))"
        )
        sell = "PROT_ADJ移动止盈" if self._sell_mode == "prot_adj" else "跌破MA5卖出"
        return f"{base} + {sell}"

    @property
    def params(self):
        return {
            "F1": "MA5>MA10>MA20>MA60, 四条均线斜率全>0",
            "F2": f"近{self._zl}日涨停基因(涨幅≥{self._zt})",
            "F3": f"CROSS(C,MA{self._ms}) + MA5斜率>=0（当天买入，无次日补买）",
            "卖出": "PROT_ADJ移动止盈 + -10%止损 + 分层利润保护(5%/10%)",
            "sell_mode": self._sell_mode,
        }

    def compute(self, df):
        C = df["Close"].values.astype(float)
        prev_close = (
            df["prev_close"].values.astype(float)
            if "prev_close" in df.columns
            else REF(C, 1)
        )

        # ---- 计算均线 ----
        MA5 = MA(C, self._ms)
        MA10 = MA(C, self._mm)
        MA20 = MA(C, self._ml)
        MA30 = MA(C, 30)
        MA60 = MA(C, self._mx)

        # ---- F1: 严格多头排列（四线开花） ----
        # ① 四条均线斜率均 > 0
        ma5_up = MA5 > REF(MA5, 1)
        ma10_up = MA10 > REF(MA10, 1)
        ma20_up = MA20 > REF(MA20, 1)
        ma60_up = MA60 > REF(MA60, 1)
        # ② 均线排序: MA5 > MA10 > MA20 > MA60
        ma_order = (MA5 > MA10) & (MA10 > MA20) & (MA20 > MA60)
        cond_f1 = ma5_up & ma10_up & ma20_up & ma60_up & ma_order

        # ---- F2: 涨停基因（近20天内有过涨停） ----
        daily_ret = C / prev_close
        has_zt = daily_ret >= self._zt
        cond_f2 = COUNT(has_zt.astype(float), self._zl) >= 1

        # ---- F3: CROSS(C,MA5) + MA5斜率确认（当天买入，无次日补买） ----
        cross_ma5 = (C > MA5) & (REF(C, 1) <= REF(MA5, 1))
        # MA5 斜率 >= 0（不下降即可）
        ma5_slope_ok = MA5 >= REF(MA5, 1)
        cond_f3 = cross_ma5 & ma5_slope_ok

        # ---- 买入信号: F1 AND F2 AND F3，仅首次触发 ----
        qualified = cond_f1 & cond_f2 & cond_f3
        # 去重：只在信号从 False→True 的当天买入
        buy = qualified & ~REF(qualified.astype(float), 1).astype(bool)

        # ---- 始终计算 PROT_ADJ（供引擎分层利润保护） ----
        from bt_framework.examples.strategies.moving_stop_profit import compute_moving_stop
        lines = compute_moving_stop(df)
        prot_adj = lines["rangli_adjusted"].values

        # ---- 卖出信号：PROT_ADJ 移动止盈（收盘价下穿让利修正_日线） ----
        if self._sell_mode == "prot_adj":
            L = df["Low"].values.astype(float)
            sell_trailing = (C < prot_adj) & (REF(C, 1) >= REF(prot_adj, 1))
            if self._use_flash_crash:
                drop5_stop = lines["drop5_stop"].values
                sell_flash = (L <= drop5_stop) & ~np.isnan(drop5_stop)
                sell = sell_trailing | sell_flash
            else:
                sell = sell_trailing
        else:
            sell = (C < MA5) & (REF(C, 1) >= REF(MA5, 1))

        # ---- 写入 DataFrame ----
        df["signal"] = 0
        df.loc[pd.Series(buy.astype(bool), index=df.index), "signal"] = 1
        df.loc[pd.Series(sell, index=df.index), "signal"] = -1
        df["price"] = C
        df["prot_adj"] = prot_adj  # 输出PROT_ADJ供引擎分层利润保护

        # 过滤掉均线未计算完成的早期数据
        valid = ~np.isnan(MA60) & ~np.isnan(MA30) & ~np.isnan(prot_adj)
        return df.loc[valid]

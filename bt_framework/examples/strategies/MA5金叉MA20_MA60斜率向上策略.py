# -*- coding: utf-8 -*-
"""
MA5上穿MA20 + MA60斜率向上 策略。

信号链：
  1. MA60斜率向上（今日 MA60 > 昨日 MA60）
  2. MA5 上穿 MA20（金叉）→ 信号就绪
  3. 就绪后首次 Close 上穿 MA5 → 买入

分两种场景：
  - 上方金叉：金叉时 MA5/MA20 均在 MA60 之上（多头结构）
  - 下方金叉：金叉时 MA5/MA20 均在 MA60 之下（超跌反弹）

卖出三选一：
  - 让利止盈修正（prot_adj 移动止盈线被收盘价下穿）
  - 买入后一直亏损（收盘价下穿 MA5）
  - 10% 固定止损（引擎层处理）
"""

import numpy as np
import pandas as pd
from MyTT import MA

from bt_framework.base import BaseStrategy
from bt_framework.tdx_funcs import REF, CROSS
from bt_framework.examples.strategies.moving_stop_profit import compute_moving_stop


# 金叉后 Close 上穿 MA5 → 买入 / prot_adj 止盈 + MA5 跌破止损
class MA5CrossMA20_MA60SlopeStrategy(BaseStrategy):
    """
    MA60斜率向上前提下，MA5金叉MA20后等Close上穿MA5买入。
    zone="above" → 金叉发生在 MA60 之上（多头）
    zone="below" → 金叉发生在 MA60 之下（超跌反弹）
    """

    def __init__(self, zone="above"):
        if zone not in ("above", "below"):
            raise ValueError("zone 须为 'above' 或 'below'")
        self._zone = zone

    @property
    def name(self):
        label = "MA60之上" if self._zone == "above" else "MA60之下"
        return f"MA5金叉MA20({label}) + Close上穿MA5买入 + 让利止盈/MA5止损/10%止损"

    @property
    def params(self):
        return {
            "金叉区间": "MA5/MA20均在MA60之上" if self._zone == "above" else "MA5/MA20均在MA60之下",
            "买入": "MA5↑MA20金叉 → Close↑MA5",
            "卖出": "让利修正_日线 / Close↓MA5(一直亏损) / 10%止损",
        }

    def compute(self, df):
        idx = df.index
        # 统一转 Series（REF/CROSS 需要 pandas Series）
        C = pd.Series(df["Close"].values, index=idx)
        L_arr = pd.Series(df["Low"].values, index=idx)

        ma5 = pd.Series(MA(C.values, 5), index=idx)
        ma20 = pd.Series(MA(C.values, 20), index=idx)
        ma60 = pd.Series(MA(C.values, 60), index=idx)

        # MA60 斜率向上
        ma60_up = ma60 > REF(ma60, 1)

        # 金叉 / 死叉
        golden_cross = CROSS(ma5, ma20)
        dead_cross = CROSS(ma20, ma5)

        # 区间条件（在金叉发生时判断）
        if self._zone == "above":
            zone_ok = (ma5 > ma60) & (ma20 > ma60)
        else:
            zone_ok = (ma5 < ma60) & (ma20 < ma60)

        # Close 上穿 / 下穿 MA5
        close_up_ma5 = CROSS(C, ma5)
        close_dn_ma5 = CROSS(ma5, C)

        # ============================================================
        # 状态机：金叉就绪 → Close↑MA5 → 买入 → 等待下一次金叉
        # ============================================================
        n = len(C)
        buy = np.zeros(n, dtype=bool)
        armed = False
        for i in range(n):
            if np.isnan(ma60.iloc[i]):
                continue
            if golden_cross.iloc[i] and zone_ok.iloc[i] and ma60_up.iloc[i]:
                armed = True
                continue
            # 死叉或跌出区间：解除就绪
            if dead_cross.iloc[i] or (not zone_ok.iloc[i]):
                armed = False
                continue
            if armed and close_up_ma5.iloc[i]:
                buy[i] = True
                armed = False

        # ============================================================
        # 让利止盈修正线（prot_adj = rangli_adjusted）
        # ============================================================
        lines = compute_moving_stop(df)
        prot_adj = pd.Series(lines["rangli_adjusted"].values, index=idx)

        # 卖出：prot_adj 止盈 或 MA5 止损
        sell_prot = CROSS(prot_adj, C)       # Close 下穿让利修正线
        sell_ma5 = close_dn_ma5               # Close 下穿 MA5（一直亏损退出）

        sell = sell_prot | sell_ma5

        # ============================================================
        # 写入信号
        # ============================================================
        df["signal"] = 0
        df.loc[pd.Series(buy.astype(bool), index=idx), "signal"] = 1
        df.loc[pd.Series(sell, index=idx), "signal"] = -1
        df["price"] = C
        df["prot_adj"] = prot_adj  # 供引擎分层利润保护（若启用）

        valid = ~np.isnan(ma60) & ~np.isnan(prot_adj)
        return df.loc[valid]

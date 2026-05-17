# -*- coding: utf-8 -*-
"""
策略3：多头排列 + 涨停基因 + 让利止盈。

买入条件（4个条件全部满足）：
  1. MA60趋势确立：MA60连续3天逐日上升 + 3日斜率>0 + MA20的2日斜率 > MA60的2日斜率
  2. 均线多头排列：MA20>MA60 + MA5>MA60 + MA5的2日斜率>0 + MA60的3日斜率>0
  3. 收盘站上MA5（两种情况任一）：
     a) 收盘上穿MA5 — 昨日Close≤MA5，今日Close>MA5（趋势反转）
     b) 盘中下探MA5拉回 — 今日最低<MA5，收盘>MA5（支撑确认）
  4. 涨停/炸板基因：前30天内有涨停或炸板，且连续涨停不超过3个

卖出条件：
  - 让利修正止盈：收盘价下穿 prot_adj（让利修正日线）→ 卖出
  - 10%硬止损：亏损达10%无条件卖出（引擎层执行）
  - Close下穿MA5 不再单独触发卖出（避免洗盘被震出）
"""

import numpy as np
import pandas as pd
from MyTT import MA

from bt_framework.base import BaseStrategy
from bt_framework.tdx_funcs import REF, CROSS
from bt_framework.examples.limit_up_box import is_limit_up
from bt_framework.examples.strategies.moving_stop_profit import compute_moving_stop


# 策略3：均线多头排列 + 涨停基因 + 盘中突破MA5 + 让利止盈
class BullishBreakoutBoxStrategy(BaseStrategy):
    """
    多头均线排列下，High上穿MA5触发买入，叠加30天涨停基因筛选。
    卖出仅依赖prot_adj让利止盈 + 10%硬止损，不因跌破MA5离场。
    """

    def __init__(self, limit_up_lookback=30):
        self._lu_lookback = limit_up_lookback

    @property
    def name(self):
        return "多头排列+涨停基因+让利止盈"

    @property
    def params(self):
        return {
            "买入": "MA60连3天↑ + MA多头排列 + Close↑MA5/盘中探MA5拉回 + 30天有涨停/炸板(连板≤3)",
            "卖出": "让利修正_日线(prot_adj) / 10%硬止损",
            "涨停回溯": f"{self._lu_lookback}天",
        }

    @staticmethod
    def _check_limit_up_history(close_arr, high_arr, prev_close_arr, end_idx, lookback):
        """
        检查前 lookback 天内：
        - 是否至少有1个涨停（含炸板）
        - 连续涨停天数是否 ≤ 3
        返回 (has_limit_up: bool, max_consecutive: int)
        """
        start = max(0, end_idx - lookback)
        has_one = False
        max_consec = 0
        cur_consec = 0
        for i in range(start, end_idx):
            if is_limit_up(high_arr[i], close_arr[i], prev_close_arr[i]):
                has_one = True
                cur_consec += 1
                max_consec = max(max_consec, cur_consec)
            else:
                cur_consec = 0
        return has_one, max_consec

    def compute(self, df):
        idx = df.index
        n = len(df)

        # 统一转 Series（REF/CROSS 需要 pandas Series）
        C = pd.Series(df["Close"].values.astype(float), index=idx)
        H = pd.Series(df["High"].values.astype(float), index=idx)
        L = pd.Series(df["Low"].values.astype(float), index=idx)

        ma5 = pd.Series(MA(C.values, 5), index=idx)
        ma20 = pd.Series(MA(C.values, 20), index=idx)
        ma60 = pd.Series(MA(C.values, 60), index=idx)

        # ============================================================
        # 条件1：MA60趋势确立
        #   - MA60连续3天逐日上升
        #   - MA60的3日斜率 > 0
        #   - MA20的2日斜率 > MA60的2日斜率（短均加速快于长均）
        # ============================================================
        ma60_up_3d = (
            (ma60 > REF(ma60, 1))
            & (REF(ma60, 1) > REF(ma60, 2))
            & (REF(ma60, 2) > REF(ma60, 3))
        )
        slope_ma60_3 = (ma60 - REF(ma60, 3)) / 3.0
        slope_ma20_2 = (ma20 - REF(ma20, 2)) / 2.0
        slope_ma60_2 = (ma60 - REF(ma60, 2)) / 2.0

        cond1 = (
            ma60_up_3d
            & (slope_ma60_3 > 0)
            & (slope_ma20_2 > slope_ma60_2)
        )

        # ============================================================
        # 条件2：均线多头排列
        #   - MA20 > MA60
        #   - MA5 > MA60
        #   - MA5的2日斜率 > 0
        #   - MA60的3日斜率 > 0
        # ============================================================
        slope_ma5_2 = (ma5 - REF(ma5, 2)) / 2.0
        cond2 = (
            (ma20 > ma60)
            & (ma5 > ma60)
            & (slope_ma5_2 > 0)
            & (slope_ma60_3 > 0)
        )

        # ============================================================
        # 条件3：收盘站上MA5（两种情况任一）：
        #   a) 收盘上穿MA5 — 昨日Close≤MA5，今日Close>MA5（趋势反转）
        #   b) 盘中下探拉回 — 今日最低<MA5，但收盘>MA5（支撑确认）
        # ============================================================
        close_cross_ma5 = CROSS(C, ma5)
        dip_and_recover = (L < ma5) & (C > ma5)
        cond3 = close_cross_ma5 | dip_and_recover

        # ============================================================
        # 基础买入信号（条件1 + 条件2 + 条件3，向量化部分）
        # 条件4（涨停基因）在循环中逐日检查
        # ============================================================
        base_signal = cond1 & cond2 & cond3

        # numpy 数组用于涨停检测
        C_arr = C.values
        H_arr = H.values
        L_arr = L.values
        prev_close_arr = np.roll(C_arr, 1)
        prev_close_arr[0] = C_arr[0]

        buy = np.zeros(n, dtype=bool)
        buy_reasons = [None] * n
        buy_reason_details = [None] * n

        buy_candidates = np.where(base_signal)[0]
        min_idx = max(60, self._lu_lookback) + 5

        for i in buy_candidates:
            if i < min_idx:
                continue

            # ---- 条件4：前30天内有涨停 + 连续涨停不超过3个 ----
            has_lu, max_consec = self._check_limit_up_history(
                C_arr, H_arr, prev_close_arr, i, self._lu_lookback
            )
            if not has_lu or max_consec > 3:
                continue

            # 全部4个条件满足
            buy[i] = True
            buy_reasons[i] = "多头排列+涨停/炸板基因+盘中探MA5收盘站回"
            buy_reason_details[i] = {
                "均线": "MA60连3天↑, 多头排列, MA20加速快于MA60",
                "探MA5拉回": f"最低{L_arr[i]:.2f}<MA5{ma5.iloc[i]:.2f}, 收盘{C_arr[i]:.2f}>MA5",
                "涨停基因": f"前{self._lu_lookback}天有涨停/炸板, 最多连板{max_consec}个",
            }

        # ============================================================
        # 卖出：仅 prot_adj 让利修正止盈（不含 Close↓MA5）
        # 10%硬止损由引擎层执行
        # ============================================================
        lines = compute_moving_stop(df)
        prot_adj = pd.Series(lines["rangli_adjusted"].values, index=idx)

        sell = CROSS(prot_adj, C)  # Close 下穿让利修正日线

        # ============================================================
        # 写入信号
        # ============================================================
        df = df.copy()
        df["signal"] = 0
        df.loc[pd.Series(buy.astype(bool), index=idx), "signal"] = 1
        df.loc[pd.Series(sell, index=idx), "signal"] = -1
        df["price"] = C
        df["prot_adj"] = prot_adj
        df["_buy_reason"] = buy_reasons
        df["_buy_reason_detail"] = buy_reason_details

        valid = ~np.isnan(ma60) & ~np.isnan(prot_adj)
        return df.loc[valid]

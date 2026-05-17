# -*- coding: utf-8 -*-
"""
涨停箱体突破 + 分层仓位管理策略。

买入：同 BoxBreakoutStrategy（最近箱体内第1/2/3涨停K线上穿）
卖出：由引擎 _check_position_mgmt() 全权管理：
  1. 利润达标减仓（+10%/+20%/+30% 各卖10%原始仓位）
  2. K线风险减仓（长上影线 / 大阴包阳，互斥，30%）
  3. MA5 破位（30%）/ 回补
  4. MA20 最终清仓

本策略不生成 sell 信号（signal 永远不设 -1），所有卖出由引擎仓位管理驱动。
输出额外列：ma5, ma20, long_upper_shadow, bearish_engulfing。
"""

import numpy as np
import pandas as pd
from MyTT import MA, REF

from bt_framework.base import BaseStrategy
from bt_framework.examples.strategies.box_breakout_strategy import BoxBreakoutStrategy


class BoxBreakoutPositionStrategy(BoxBreakoutStrategy):
    """涨停箱体突破 + 分层仓位管理"""

    def __init__(self):
        super().__init__(sell_mode="prot_adj")

    @property
    def name(self):
        return "箱体突破(最近箱体第1~3涨停K线上穿) + 分层仓位管理"

    @property
    def params(self):
        return {
            "买入": "最近箱体内第1/2/3个涨停/炸板K线最高价被上穿",
            "卖出": "分层仓位管理(利润+10/20/30%各减10% + K线风险30% + MA5破位30% + MA20清仓)",
        }

    def compute(self, df):
        C = df["Close"].values.astype(float)
        O = df["Open"].values.astype(float)
        H = df["High"].values.astype(float)
        L = df["Low"].values.astype(float)

        # ── 1. 计算箱体突破买入信号（复用父类） ──
        prev_close_raw = (
            df["prev_close"].values.astype(float)
            if "prev_close" in df.columns
            else REF(C, 1)
        )

        from bt_framework.examples.limit_up_box import compute_boxes_for_df

        result = compute_boxes_for_df(df, code=None)
        if result is None or not result.get("boxes"):
            df["signal"] = 0
            df["price"] = C
            self._add_position_mgmt_columns(df, C, O, H, L)
            return df

        boxes = result["boxes"]
        boxes_sorted = sorted(boxes, key=lambda b: b["top_date"], reverse=True)

        n = len(df)
        dates = df.index
        buy_qualified = np.zeros(n, dtype=bool)
        buy_reasons = [""] * n
        buy_reason_details = [None] * n

        for i in range(n):
            if i == 0:
                continue

            current_date = dates[i]
            date_str = current_date.strftime("%Y-%m-%d") if hasattr(current_date, "strftime") else str(current_date)[:10]

            nearest_box = None
            for box in boxes_sorted:
                if box["top_date"] <= date_str:
                    candles = box.get("limit_up_candles", [])
                    if candles:
                        nearest_box = box
                        break

            if nearest_box is None:
                continue

            candles = nearest_box["limit_up_candles"]
            n_check = min(3, len(candles))

            for ci in range(n_check):
                candle = candles[ci]
                candle_high = candle["high"]
                if prev_close_raw[i] < candle_high < C[i]:
                    buy_qualified[i] = True
                    buy_reasons[i] = "箱体突破"
                    buy_reason_details[i] = {
                        "candle_index": ci,
                        "candle_date": candle["date"],
                        "candle_high": candle_high,
                        "is_zhaban": candle.get("is_zhaban", False),
                        "box_bottom_date": nearest_box["bottom_date"],
                        "box_top_date": nearest_box["top_date"],
                    }
                    break

        # 去重：只在信号首次触发当天买入
        buy = buy_qualified & ~REF(buy_qualified.astype(float), 1).astype(bool)

        # ── 2. 不生成 sell 信号（由引擎仓位管理负责） ──
        df["signal"] = 0
        df.loc[pd.Series(buy, index=df.index), "signal"] = 1
        df["price"] = C
        df["_buy_reason"] = buy_reasons
        df["_buy_reason_detail"] = buy_reason_details

        # ── 3. 添加仓位管理所需列 ──
        self._add_position_mgmt_columns(df, C, O, H, L)

        valid = ~np.isnan(C)
        return df.loc[valid]

    def _add_position_mgmt_columns(self, df, C, O, H, L):
        """添加 MA5, MA20, K线形态列"""
        # 均线
        df["ma5"] = MA(C, 5)
        df["ma20"] = MA(C, 20)

        # 长上影线：上影线 > 实体×2 且 上影线/Close > 3%
        body = np.abs(C - O)
        upper_shadow = H - np.maximum(O, C)
        long_upper = (upper_shadow > body * 2) & (upper_shadow / C > 0.03)
        df["long_upper_shadow"] = long_upper.astype(int)

        # 大阴包阳：
        #   前阳（前Close > 前Open）、今阴（Close < Open）、
        #   今实体 > 前实体、包覆前K线（Close < 前Open 且 Open > 前Close）
        prev_C = REF(C, 1)
        prev_O = REF(O, 1)
        prev_body = np.abs(prev_C - prev_O)
        cur_body = np.abs(C - O)
        prev_bullish = prev_C > prev_O
        cur_bearish = C < O
        engulfing = (
            prev_bullish
            & cur_bearish
            & (C < prev_O)
            & (O > prev_C)
            & (cur_body > prev_body)
        )
        df["bearish_engulfing"] = engulfing.astype(int)

        # 阳包阴/阳包阳：今日阳线(Close>Open) 且 Close > 昨日Open
        today_bullish = C > O
        bao = today_bullish & (C > prev_O)
        df["yang_bao"] = bao.astype(int)

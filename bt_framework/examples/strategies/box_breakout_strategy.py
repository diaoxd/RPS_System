# -*- coding: utf-8 -*-
"""
涨停箱体突破选股子策略。

买入条件：
  在交易日 T，找到该股票最近已形成的涨停箱体（top_date <= T，limit_up_candles 非空），
  检查价格是否上穿该箱体内第1/2/3个涨停/炸板K线的最高价：
    prev_close < candle.high AND close > candle.high
  任一满足即买入。

卖出条件：
  - "ma5": 收盘价跌破 MA5
  - "prot_adj": 收盘价跌破 PROT_ADJ 移动止盈线
  均由引擎风控补充：-10%止损 + 分层利润保护(5%/10%)

每只股票只在信号首次触发时买入，持有期间不重复买入。
"""

import numpy as np
import pandas as pd
from MyTT import MA, REF

from bt_framework.base import BaseStrategy


class BoxBreakoutStrategy(BaseStrategy):
    """涨停箱体突破选股"""

    def __init__(self, sell_mode="ma5"):
        self._sell_mode = sell_mode

    @property
    def name(self):
        sell = "PROT_ADJ移动止盈" if self._sell_mode == "prot_adj" else "跌破MA5卖出"
        return f"箱体突破(最近箱体第1~3涨停K线上穿) + {sell}"

    @property
    def params(self):
        return {
            "买入": "最近箱体内第1/2/3个涨停/炸板K线最高价被上穿",
            "卖出": "PROT_ADJ移动止盈 + -10%止损 + 分层利润保护(5%/10%)" if self._sell_mode == "prot_adj" else "跌破MA5 + -10%止损 + 分层利润保护(5%/10%)",
            "sell_mode": self._sell_mode,
        }

    def compute(self, df):
        from bt_framework.examples.limit_up_box import compute_boxes_for_df

        C = df["Close"].values.astype(float)
        prev_close = (
            df["prev_close"].values.astype(float)
            if "prev_close" in df.columns
            else REF(C, 1)
        )

        # ── 1. 计算所有涨停箱体（一次调用，含 limit_up_candles）──
        result = compute_boxes_for_df(df, code=None)
        if result is None or not result.get("boxes"):
            df["signal"] = 0
            df["price"] = C
            return df

        boxes = result["boxes"]

        # 按 top_date 降序排列（最近的在前）
        boxes_sorted = sorted(boxes, key=lambda b: b["top_date"], reverse=True)

        # ── 2. 逐日判断 ──
        n = len(df)
        dates = df.index
        buy_qualified = np.zeros(n, dtype=bool)

        # 买入原因追踪
        buy_reasons = [""] * n
        buy_reason_details = [None] * n

        for i in range(n):
            if i == 0:
                continue  # 第一天无 prev_close

            current_date = dates[i]
            date_str = current_date.strftime("%Y-%m-%d") if hasattr(current_date, "strftime") else str(current_date)[:10]

            # 找最近箱体：top_date <= T 且 limit_up_candles 非空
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
                if prev_close[i] < candle_high < C[i]:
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
                    break  # 一个突破即可

        # ── 3. 去重：只在信号从 False→True 当天买入 ──
        buy = buy_qualified & ~REF(buy_qualified.astype(float), 1).astype(bool)

        # ── 4. 卖出信号 ──
        if self._sell_mode == "prot_adj":
            from bt_framework.examples.strategies.moving_stop_profit import compute_moving_stop
            lines = compute_moving_stop(df)
            prot_adj = lines["rangli_adjusted"].values
            sell = (C < prot_adj) & (REF(C, 1) >= REF(prot_adj, 1))
        else:
            MA5 = MA(C, 5)
            sell = (C < MA5) & (REF(C, 1) >= REF(MA5, 1))

        # ── 5. 写入 DataFrame ──
        df["signal"] = 0
        df.loc[pd.Series(buy, index=df.index), "signal"] = 1
        df.loc[pd.Series(sell, index=df.index), "signal"] = -1
        df["price"] = C
        df["_buy_reason"] = buy_reasons
        df["_buy_reason_detail"] = buy_reason_details

        if self._sell_mode == "prot_adj":
            df["prot_adj"] = prot_adj

        # 过滤早期无效数据
        valid = ~np.isnan(C)
        return df.loc[valid]

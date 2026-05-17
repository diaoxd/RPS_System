# -*- coding: utf-8 -*-
"""
策略4：策略3入场 + 三重卖出保护。

═══════════════════════════════════════════════════════════════
                    策略4 子策略组合说明
═══════════════════════════════════════════════════════════════

【买入子策略】（继承策略3，4个条件全部满足）
  子策略A — MA60趋势确立
    - MA60连续3天逐日上升（每天都比前一天高）
    - MA60的3日斜率 > 0（净变化为正）
    - MA20的2日斜率 > MA60的2日斜率（短均加速快于长均）{这个可能要去掉}

  子策略B — 均线多头排列
    - MA20 > MA60（中期均线在长期之上）
    - MA5 > MA60（短期均线也在长期之上）
    - MA5的2日斜率 > 0（短期均线向上）{不一定}
    - 

  子策略C — 收盘站上MA5（两种情况任一）
    - Ca：收盘上穿MA5 — 昨日Close ≤ MA5，今日Close > MA5（趋势反转）
    - Cb：盘中下探MA5后拉回 — 今日最低 < MA5，但收盘 > MA5（支撑确认）

  子策略D — 涨停/炸板基因
    - 前30个交易日内至少出现过1次涨停或炸板
    - 连续涨停不超过3天（排除一字板妖股）

  子策略E — MA60偏离度 < 10%
    - (收盘价 - MA60) / MA60 × 100% < 10%
    - 贴近MA60买入，避免追高（回测数据：偏离<10%胜率37% vs 偏离>40%胜率22%）

  组合方式：A ∩ B ∩ C ∩ D ∩ E（五个条件全部满足才买入）

───────────────────────────────────────────────────────────────

【卖出子策略】（三重保护，任一触发即卖出）
  子策略X — 让利修正止盈（prot_adj）
    - 收盘价下穿"让利修正日线" → 卖出
    - 特点：跟涨不跟跌，锁定已得利润，允许正常回撤
    - 适用场景：盈利中 → 保护利润不被大幅回吐

  子策略Y — MA5止损（Close↓MA5）
    - 收盘价下穿MA5 → 卖出
    - 适用场景：亏损中 → 防止温水煮青蛙，及时截断亏损
    - 对比策略3：策略3去掉了Y，导致106笔拖到-10%才割肉

  子策略Z — 10%硬止损（引擎层）
    - 亏损达10% → 强制卖出
    - 适用场景：极端行情 → 最后的兜底红线

  子策略Z1 -大阴包阳 卖出
    - 如果昨天是阳线，涨幅超6个点；
    - 今天阴险，盖头盖尾，止损卖出；如果这个时候的close价大于让利修正价，也卖出。
    - 后面有机会，再买回

  组合方式：X ∪ Y ∪ Z（三个条件任一触发即卖出）

───────────────────────────────────────────────────────────────

【对比策略3的关键区别】

            策略3                    策略4
  卖出1     prot_adj 止盈 ✓          prot_adj 止盈 ✓
  卖出2     —（无）                  Close↓MA5 ✓（加回来）
  卖出3     10%止损 ✓               10%止损 ✓

  策略3问题：去掉Close↓MA5后，106笔交易拖到-10%止损，亏69万
  策略4预期：Close↓MA5及时截断亏损，减少10%止损触发频率
═══════════════════════════════════════════════════════════════
"""

import numpy as np
import pandas as pd
from MyTT import MA

from bt_framework.base import BaseStrategy
from bt_framework.tdx_funcs import REF, CROSS
from bt_framework.examples.limit_up_box import is_limit_up
from bt_framework.examples.strategies.moving_stop_profit import compute_moving_stop


# 策略4：多头排列 + 涨停/炸板基因 + 收盘站上MA5 买入，三重卖出保护
class MultiProtectSellStrategy(BaseStrategy):
    """
    策略4：
      买入 = A∩B∩C∩D∩E（MA60趋势 + 多头排列 + Close↑MA5 + 涨停基因 + MA60偏离<10%）
      卖出 = prot_adj止盈 + Close↓MA5止损 + 10%硬止损（三重保护）

    与策略3的区别：
      1. 卖出端加回 Close↓MA5，防止亏损拖到-10%才割
      2. 买入端新增 MA60偏离度<10%（避免追高，回测数据：贴近MA60胜率37%）
    """

    def __init__(self, limit_up_lookback=30):
        self._lu_lookback = limit_up_lookback

    @property
    def name(self):
        return "策略4-五条件买入+三重卖出保护"

    @property
    def params(self):
        return {
            "买入子策略": "A(MA60趋势)∩B(多头排列)∩C(Close↑MA5)∩D(涨停基因)∩E(MA60偏离<10%)",
            "卖出子策略": "X(prot_adj止盈)∪Y(Close↓MA5)∪Z(10%硬止损)",
            "对比策略3": "加回Close↓MA5卖出 + 新增MA60偏离<10%过滤",
            "涨停回溯": f"{self._lu_lookback}天",
        }

    @staticmethod
    def _check_limit_up_history(close_arr, high_arr, prev_close_arr, end_idx, lookback):
        """检查前 lookback 天内是否有涨停/炸板，且连板 ≤ 3"""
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

        # 统一转 Series
        C = pd.Series(df["Close"].values.astype(float), index=idx)
        H = pd.Series(df["High"].values.astype(float), index=idx)
        L = pd.Series(df["Low"].values.astype(float), index=idx)

        ma5 = pd.Series(MA(C.values, 5), index=idx)
        ma20 = pd.Series(MA(C.values, 20), index=idx)
        ma60 = pd.Series(MA(C.values, 60), index=idx)

        # ============================================================
        # 买入子策略A：MA60趋势确立
        # ============================================================
        ma60_up_3d = (
            (ma60 > REF(ma60, 1))
            & (REF(ma60, 1) > REF(ma60, 2))
            & (REF(ma60, 2) > REF(ma60, 3))
        )
        slope_ma60_3 = (ma60 - REF(ma60, 3)) / 3.0
        slope_ma20_2 = (ma20 - REF(ma20, 2)) / 2.0
        slope_ma60_2 = (ma60 - REF(ma60, 2)) / 2.0

        cond_A = (
            ma60_up_3d
            & (slope_ma60_3 > 0)
            & (slope_ma20_2 > slope_ma60_2)
        )

        # ============================================================
        # 买入子策略B：均线多头排列
        # ============================================================
        slope_ma5_2 = (ma5 - REF(ma5, 2)) / 2.0
        cond_B = (
            (ma20 > ma60)
            & (ma5 > ma60)
            & (slope_ma5_2 > 0)
            & (slope_ma60_3 > 0)
        )

        # ============================================================
        # 买入子策略C：收盘站上MA5（Ca或Cb）
        #   Ca = 收盘上穿MA5（趋势反转）
        #   Cb = 盘中下探MA5后拉回（支撑确认）
        # ============================================================
        sub_Ca = CROSS(C, ma5)
        sub_Cb = (L < ma5) & (C > ma5)
        cond_C = sub_Ca | sub_Cb

        # ============================================================
        # 基础买入信号 = A ∩ B ∩ C（向量化）
        # 子策略D（涨停基因）在循环中逐日检查
        # ============================================================
        base_signal = cond_A & cond_B & cond_C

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

            # ---- 买入子策略D：涨停/炸板基因 ----
            has_lu, max_consec = self._check_limit_up_history(
                C_arr, H_arr, prev_close_arr, i, self._lu_lookback
            )
            if not has_lu or max_consec > 3:
                continue

            # ---- 买入子策略E：MA60偏离度 < 10% ----
            ma60_val = ma60.iloc[i]
            deviation = (C_arr[i] - ma60_val) / ma60_val * 100
            if deviation >= 10:
                continue

            # A ∩ B ∩ C ∩ D ∩ E 全部满足
            buy[i] = True
            buy_reasons[i] = "策略4: A(MA60趋势)+B(多头排列)+C(Close↑MA5)+D(涨停基因)+E(MA60偏离<10%)"
            buy_reason_details[i] = {
                "A-MA60趋势": "MA60连3天↑, MA20加速快于MA60",
                "B-多头排列": "MA20>MA60, MA5>MA60, 各均线斜率向上",
                "C-站上MA5": f"收盘{C_arr[i]:.2f}>MA5{ma5.iloc[i]:.2f}" if sub_Ca.iloc[i]
                               else f"最低{L_arr[i]:.2f}<MA5{ma5.iloc[i]:.2f}, 收盘拉回{C_arr[i]:.2f}",
                "D-涨停基因": f"前{self._lu_lookback}天有涨停/炸板, 最多连板{max_consec}个",
                "E-MA60偏离": f"偏离{deviation:.1f}% < 10%",
            }

        # ============================================================
        # 卖出子策略
        # ============================================================
        lines = compute_moving_stop(df)
        prot_adj = pd.Series(lines["rangli_adjusted"].values, index=idx)

        # 子策略X：prot_adj 让利修正止盈（盈利保护）
        sell_X = CROSS(prot_adj, C)

        # 子策略Y：Close↓MA5 止损（亏损截断 — 策略3缺失此项）
        sell_Y = CROSS(ma5, C)

        # X ∪ Y（子策略Z=10%硬止损由引擎层执行）
        sell = sell_X | sell_Y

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

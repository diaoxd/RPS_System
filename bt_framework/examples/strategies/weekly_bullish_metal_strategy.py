# -*- coding: utf-8 -*-
"""
周线做多金属K线策略 V5 — 日线MA结构过滤 + 四路径买入 + 分拨止盈 + MA5趋势止损。

V4 → V5 变更:
  1. 删除 MA5 上行要求
  2. 新增日线MA结构前置过滤: MA60 3天上行(或2天走平) + MA20>MA60 + MA20 3天非降
  3. Close偏离MA60上限: 20% → 50%
  4. 周涨幅范围: 15%~30% → 10%~35%
  5. 新增路径3: MA20>MA60 + 两者上行 + 周Close穿越MA5和MA10
  6. 新增路径4: 四线全穿(MA5/10/20/60) + 突破力度 > 下影幅度

用法:
    cd c:/tool/RPS市场分析系统
    python bt_framework/examples/strategies/weekly_bullish_metal_strategy.py
"""

import os
import sys
import json
import re
import dataclasses
from collections import defaultdict, namedtuple
from datetime import datetime

import numpy as np
import pandas as pd

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, _PROJECT_ROOT)

from bt_framework.engine import BacktestEngine, TradeRecord
from bt_framework.examples.sub_strategies.composer import ComposedStrategy
from bt_framework.examples.sub_strategies.indicators.ma_lines import MA5_10_20_60
from bt_framework.examples.sub_strategies.indicators.weekly_ma_columns import WeeklyMAPrecompute
from bt_framework.examples.sub_strategies.indicators.weekly_metal_signal import WeeklyMetalSignal
from bt_framework.examples.sub_strategies.indicators.prot_adj import PROTADJIndicator
from bt_framework.examples.sub_strategies.buy.weekly_bullish_metal import WeeklyBullishMetalBuy
from bt_framework.examples.sub_strategies.buy.veto_filters import RPSPoolFilter
from bt_framework.examples.sub_strategies.risk.weekly_metal_profit_take import WeeklyMetalProfitTake
from bt_framework.examples.sub_strategies.risk.weekly_metal_profit_take_v52 import WeeklyMetalProfitTakeV52
from bt_framework.examples.sub_strategies.filters.weekly_ma60_deviation import WeeklyMA60DeviationFilter
from bt_framework.examples.strategies.weekly_metal_config import WeeklyMetalParams
from bt_framework.rps_stock_cache import RPSStockCache

_PICKLE_PATH = os.path.join(_PROJECT_ROOT, "bt_framework", "data", "stock_daily.pkl")
_DAILY_ENHANCED_PATH = os.path.join(_PROJECT_ROOT, "bt_framework", "data", "stock_daily_enhanced.pkl")

STRATEGY_VERSION = "V5.1"


class WeeklyBullishMetalStrategy(ComposedStrategy):
    """周线做多金属K线策略V5.1：日线MA结构过滤 + 四路径买入 + 分拨止盈 + MA5/红柱双线动态止损"""

    def __init__(self, params: WeeklyMetalParams = None):
        self._p = params or WeeklyMetalParams()
        p = self._p
        super().__init__(
            name=f"周线做多金属K线({STRATEGY_VERSION})",
            indicator_subs=[
                WeeklyMAPrecompute(),
                MA5_10_20_60(),
                WeeklyMetalSignal(),
                PROTADJIndicator(),
            ],
            buy_subs=[
                WeeklyBullishMetalBuy(
                    min_weekly_gain=p.min_weekly_gain,
                    max_weekly_gain=p.max_weekly_gain,
                    max_ma60_close_deviation=p.max_ma60_close_deviation,
                    enable_ma5_above_ma20=p.enable_ma5_above_ma20,
                    enable_ma60_up_cross=p.enable_ma60_up_cross,
                    ma20_3d_slope_threshold=p.ma20_3d_slope_threshold,
                    ma60_flat_threshold=p.ma60_flat_threshold,
                    enable_path1_red_metal=p.enable_path1_red_metal,
                    enable_path3_quality_cross=p.enable_path3_quality_cross,
                    enable_path4_four_cross=p.enable_path4_four_cross,
                ),
            ],
            buy_mode="or",
            sell_subs=[],
            sell_mode=None,
            risk_rules=[
                WeeklyMetalProfitTake(
                    profit_tiers=p.profit_tiers,
                    red_ref_min_gain=p.red_ref_min_gain,
                    stop_ma5_pct=p.stop_ma5_pct,
                    stop_ma10_pct=p.stop_ma10_pct,
                    buyback_pct=p.buyback_pct,
                ),
            ],
            buy_filters=[
                WeeklyMA60DeviationFilter(threshold=p.ma60_filter_threshold),
            ],
        )

    def config_summary(self):
        """返回策略完整配置（供回测日志/可视化UI使用）"""
        p = self._p
        return {
            "version": STRATEGY_VERSION,
            "买入条件": {
                "周涨幅范围": f"{p.min_weekly_gain:.0%}~{p.max_weekly_gain:.0%}",
                "MA60偏离上限": f"{p.max_ma60_close_deviation:.0%}",
                "MA5>MA20开关": p.enable_ma5_above_ma20,
                "路径1(红金属)": p.enable_path1_red_metal,
                "路径2(MA60上行穿越)": p.enable_ma60_up_cross,
                "路径3(MA5+MA10双穿越)": p.enable_path3_quality_cross,
                "路径4(四线全穿)": p.enable_path4_four_cross,
            },
            "买入过滤": {
                "MA60偏离否决阈值": f"{p.ma60_filter_threshold:.0%}",
            },
            "日线MA结构过滤(V5新增)": {
                "MA60三日非降(走平阈值)": f"{p.ma60_flat_threshold:.1%}",
                "MA20>MA60": "是",
                "MA20三日斜率下限": f"{p.ma20_3d_slope_threshold:.1%}",
            },
            "分拨止盈": [
                f"+{round((m-1)*100)}%卖{round(pct*100)}%"
                for m, pct in p.profit_tiers
            ],
            "V5.1三线止损+回补": {
                "红柱参考最低涨幅": f"≥{p.red_ref_min_gain:.0%}",
                "破MA5": f"卖原始{p.stop_ma5_pct:.0%}(不够则当前{p.stop_ma5_pct:.0%}),价=MA5",
                "破MA10": f"卖原始{p.stop_ma10_pct:.0%}(不够则当前{p.stop_ma10_pct:.0%}),价=MA10",
                "破红柱min(C,O)": "全清",
                "无红柱+亏损": "破MA5/MA10各减当前50%",
                "回补条件": "MA5/10>MA20/60 + 四线上行 + Close>MA5",
                "回补比例": f"原始仓位{p.buyback_pct:.0%}",
            },
            "资金管理": {
                "最低买入现金": f"{p.min_cash_to_buy:,.0f}",
                "每只股票固定金额": f"{p.fixed_per_stock:,.0f}",
            },
        }


# V5.3 保留兼容
STRATEGY_VERSION_V53 = "V5.3"
STRATEGY_VERSION_V54 = "V5.4"
STRATEGY_VERSION_V52 = "V5.2"


class WeeklyBullishMetalStrategyV53(ComposedStrategy):
    """周线做多金属K线策略V5.3：路径3蓝转多增强 + MA5容差止损"""

    def __init__(self, params: WeeklyMetalParams = None):
        if params is None:
            params = WeeklyMetalParams()
            params.min_weekly_gain = 0.08
            params.max_weekly_gain = 0.25
            params.enable_path1_red_metal = False
            params.enable_ma60_up_cross = False
            params.enable_path3_quality_cross = True
            params.enable_path4_four_cross = False
            params.enable_blue_to_bull = True
            params.stop_ma5_tolerance = 0.02
        self._p = params
        p = self._p
        super().__init__(
            name=f"周线做多金属K线({STRATEGY_VERSION_V53})",
            indicator_subs=[
                WeeklyMAPrecompute(),
                MA5_10_20_60(),
                WeeklyMetalSignal(),
                PROTADJIndicator(),
            ],
            buy_subs=[
                WeeklyBullishMetalBuy(
                    min_weekly_gain=p.min_weekly_gain,
                    max_weekly_gain=p.max_weekly_gain,
                    max_ma60_close_deviation=p.max_ma60_close_deviation,
                    enable_ma5_above_ma20=p.enable_ma5_above_ma20,
                    enable_ma60_up_cross=p.enable_ma60_up_cross,
                    ma20_3d_slope_threshold=p.ma20_3d_slope_threshold,
                    ma60_flat_threshold=p.ma60_flat_threshold,
                    enable_path1_red_metal=p.enable_path1_red_metal,
                    enable_path3_quality_cross=p.enable_path3_quality_cross,
                    enable_path4_four_cross=p.enable_path4_four_cross,
                    enable_blue_to_bull=p.enable_blue_to_bull,
                ),
            ],
            buy_mode="or",
            sell_subs=[],
            sell_mode=None,
            risk_rules=[
                WeeklyMetalProfitTake(
                    profit_tiers=p.profit_tiers,
                    red_ref_min_gain=p.red_ref_min_gain,
                    stop_ma5_pct=p.stop_ma5_pct,
                    stop_ma10_pct=p.stop_ma10_pct,
                    buyback_pct=p.buyback_pct,
                    stop_ma5_tolerance=p.stop_ma5_tolerance,
                ),
            ],
            buy_filters=[
                WeeklyMA60DeviationFilter(threshold=p.ma60_filter_threshold),
            ],
        )

    def config_summary(self):
        p = self._p
        return {
            "version": STRATEGY_VERSION_V53,
            "买入条件": {
                "周涨幅范围": f"{p.min_weekly_gain:.0%}~{p.max_weekly_gain:.0%}",
                "MA60偏离上限": f"{p.max_ma60_close_deviation:.0%}",
                "路径3(MA5+MA10双穿越)": p.enable_path3_quality_cross,
                "蓝转多": p.enable_blue_to_bull,
            },
            "买入过滤": {
                "MA60偏离否决阈值": f"{p.ma60_filter_threshold:.0%}",
            },
            "日线MA结构过滤": {
                "MA60三日非降(走平阈值)": f"{p.ma60_flat_threshold:.1%}",
                "MA20>MA60": "是",
                "MA20三日斜率下限": f"{p.ma20_3d_slope_threshold:.1%}",
            },
            "分拨止盈": [
                f"+{round((m-1)*100)}%卖{round(pct*100)}%"
                for m, pct in p.profit_tiers
            ],
            "V5.3三线止损+回补": {
                "MA5容差": f"{p.stop_ma5_tolerance:.0%}",
                "红柱参考最低涨幅": f"≥{p.red_ref_min_gain:.0%}",
                "破MA5": f"卖原始{p.stop_ma5_pct:.0%}(价=MA5×{1-p.stop_ma5_tolerance:.2f})",
                "破MA10": f"卖原始{p.stop_ma10_pct:.0%}(价=MA10)",
                "破红柱min(C,O)": "全清",
                "无红柱+亏损": "破MA5/MA10各减当前50%",
                "回补条件": "MA5/10>MA20/60 + 四线上行 + Close>MA5",
                "回补比例": f"原始仓位{p.buyback_pct:.0%}",
            },
            "资金管理": {
                "最低买入现金": f"{p.min_cash_to_buy:,.0f}",
                "每只股票固定金额": f"{p.fixed_per_stock:,.0f}",
            },
        }


# ============================================================
# V5.4: V5.3 + RPS候选池买入过滤
# ============================================================

class WeeklyBullishMetalStrategyV54(ComposedStrategy):
    """周线做多金属K线策略V5.4：V5.3 + RPS三池候选股买入过滤"""

    def __init__(self, params: WeeklyMetalParams = None):
        if params is None:
            params = WeeklyMetalParams()
            params.min_weekly_gain = 0.08
            params.max_weekly_gain = 0.25
            params.enable_path1_red_metal = False
            params.enable_ma60_up_cross = False
            params.enable_path3_quality_cross = True
            params.enable_path4_four_cross = False
            params.enable_blue_to_bull = True
            params.stop_ma5_tolerance = 0.02
        self._p = params
        p = self._p

        self._rps_cache = RPSStockCache()

        super().__init__(
            name=f"周线做多金属K线({STRATEGY_VERSION_V54})",
            indicator_subs=[
                WeeklyMAPrecompute(),
                MA5_10_20_60(),
                WeeklyMetalSignal(),
                PROTADJIndicator(),
            ],
            buy_subs=[
                WeeklyBullishMetalBuy(
                    min_weekly_gain=p.min_weekly_gain,
                    max_weekly_gain=p.max_weekly_gain,
                    max_ma60_close_deviation=p.max_ma60_close_deviation,
                    enable_ma5_above_ma20=p.enable_ma5_above_ma20,
                    enable_ma60_up_cross=p.enable_ma60_up_cross,
                    ma20_3d_slope_threshold=p.ma20_3d_slope_threshold,
                    ma60_flat_threshold=p.ma60_flat_threshold,
                    enable_path1_red_metal=p.enable_path1_red_metal,
                    enable_path3_quality_cross=p.enable_path3_quality_cross,
                    enable_path4_four_cross=p.enable_path4_four_cross,
                    enable_blue_to_bull=p.enable_blue_to_bull,
                ),
            ],
            buy_mode="or",
            sell_subs=[],
            sell_mode=None,
            risk_rules=[
                WeeklyMetalProfitTake(
                    profit_tiers=p.profit_tiers,
                    red_ref_min_gain=p.red_ref_min_gain,
                    stop_ma5_pct=p.stop_ma5_pct,
                    stop_ma10_pct=p.stop_ma10_pct,
                    buyback_pct=p.buyback_pct,
                    stop_ma5_tolerance=p.stop_ma5_tolerance,
                ),
            ],
            buy_filters=[
                WeeklyMA60DeviationFilter(threshold=p.ma60_filter_threshold),
                RPSPoolFilter(self._rps_cache),
            ],
        )

    def config_summary(self):
        p = self._p
        return {
            "version": STRATEGY_VERSION_V54,
            "买入条件": {
                "周涨幅范围": f"{p.min_weekly_gain:.0%}~{p.max_weekly_gain:.0%}",
                "MA60偏离上限": f"{p.max_ma60_close_deviation:.0%}",
                "路径3(MA5+MA10双穿越)": p.enable_path3_quality_cross,
                "蓝转多": p.enable_blue_to_bull,
            },
            "买入过滤": {
                "MA60偏离否决阈值": f"{p.ma60_filter_threshold:.0%}",
                "RPS候选池": "三池(核心/新兴/趋势)行业板块Top20个股",
            },
            "日线MA结构过滤": {
                "MA60三日非降(走平阈值)": f"{p.ma60_flat_threshold:.1%}",
                "MA20>MA60": "是",
                "MA20三日斜率下限": f"{p.ma20_3d_slope_threshold:.1%}",
            },
            "分拨止盈": [
                f"+{round((m-1)*100)}%卖{round(pct*100)}%"
                for m, pct in p.profit_tiers
            ],
            "V5.4三线止损+回补": {
                "MA5容差": f"{p.stop_ma5_tolerance:.0%}",
                "红柱参考最低涨幅": f"≥{p.red_ref_min_gain:.0%}",
                "破MA5": f"卖原始{p.stop_ma5_pct:.0%}(价=MA5×{1-p.stop_ma5_tolerance:.2f})",
                "破MA10": f"卖原始{p.stop_ma10_pct:.0%}(价=MA10)",
                "破红柱min(C,O)": "全清",
                "无红柱+亏损": "破MA5/MA10各减当前50%",
                "回补条件": "MA5/10>MA20/60 + 四线上行 + Close>MA5",
                "回补比例": f"原始仓位{p.buyback_pct:.0%}",
            },
            "资金管理": {
                "最低买入现金": f"{p.min_cash_to_buy:,.0f}",
                "每只股票固定金额": f"{p.fixed_per_stock:,.0f}",
            },
        }


class WeeklyBullishMetalStrategyV52(ComposedStrategy):
    """V5.2 分层仓位管理：3w首仓→回调加仓(MA5/MA10/MA20)→浮盈后MA5翻滚"""

    def __init__(self, params: WeeklyMetalParams = None):
        if params is None:
            params = WeeklyMetalParams()
            # 全部买入路径打开
            params.enable_path1_red_metal = True
            params.enable_ma60_up_cross = True
            params.enable_path3_quality_cross = True
            params.enable_path4_four_cross = True
            params.enable_blue_to_bull = True
            # 周涨幅限制12%~35%：提高下限过滤弱动能
            params.min_weekly_gain = 0.12
            params.max_weekly_gain = 0.35
            # 首仓3w（first_entry_amount控制首笔买入金额，fixed_per_stock控制总预算）
            params.first_entry_amount = params.total_budget * params.first_entry_pct
            params.fixed_per_stock = params.total_budget
        self._p = params
        p = self._p
        super().__init__(
            name=f"周线做多金属K线({STRATEGY_VERSION_V52})",
            indicator_subs=[
                WeeklyMAPrecompute(),
                MA5_10_20_60(),
                WeeklyMetalSignal(),
                PROTADJIndicator(),
            ],
            buy_subs=[
                WeeklyBullishMetalBuy(
                    min_weekly_gain=p.min_weekly_gain,
                    max_weekly_gain=p.max_weekly_gain,
                    max_ma60_close_deviation=p.max_ma60_close_deviation,
                    enable_ma5_above_ma20=p.enable_ma5_above_ma20,
                    enable_ma60_up_cross=p.enable_ma60_up_cross,
                    ma20_3d_slope_threshold=p.ma20_3d_slope_threshold,
                    ma60_flat_threshold=p.ma60_flat_threshold,
                    enable_path1_red_metal=p.enable_path1_red_metal,
                    enable_path3_quality_cross=p.enable_path3_quality_cross,
                    enable_path4_four_cross=p.enable_path4_four_cross,
                    enable_blue_to_bull=p.enable_blue_to_bull,
                    max_stock_price=p.max_stock_price,
                ),
            ],
            buy_mode="or",
            sell_subs=[],
            sell_mode=None,
            risk_rules=[
                WeeklyMetalProfitTakeV52(
                    profit_tiers=p.profit_tiers,
                    red_ref_min_gain=p.red_ref_min_gain,
                    minco_ref_min_gain=p.minco_ref_min_gain,
                    total_budget=p.total_budget,
                    first_entry_pct=p.first_entry_pct,
                    ma5_add_amount=p.ma5_add_amount,
                    ma10_add_amount=p.ma10_add_amount,
                    ma20_add_amount=p.ma20_add_amount,
                    ma5_buyback_amount=p.ma5_buyback_amount,
                    first_trail_pct=p.first_trail_pct,
                    add_stop_pct=p.add_stop_pct,
                    ma5_manage_pct=p.ma5_manage_pct,
                ),
            ],
            buy_filters=[
                WeeklyMA60DeviationFilter(threshold=p.ma60_filter_threshold),
            ],
        )

    def config_summary(self):
        p = self._p
        return {
            "version": STRATEGY_VERSION_V52,
            "买入条件": {
                "周涨幅范围": f"{p.min_weekly_gain:.0%}~{p.max_weekly_gain:.0%}",
                "MA60偏离上限": f"{p.max_ma60_close_deviation:.0%}",
                "股价上限": f"{p.max_stock_price:.0f}",
                "路径1(红金属)": p.enable_path1_red_metal,
                "路径2(MA60上行穿越)": p.enable_ma60_up_cross,
                "路径3(MA5+MA10双穿越)": p.enable_path3_quality_cross,
                "路径4(四线全穿)": p.enable_path4_four_cross,
                "蓝转多": p.enable_blue_to_bull,
            },
            "买入过滤": {
                "MA60偏离否决阈值": f"{p.ma60_filter_threshold:.0%}",
            },
            "日线MA结构过滤": {
                "MA60三日非降(走平阈值)": f"{p.ma60_flat_threshold:.1%}",
                "MA20>MA60": "是",
                "MA20三日斜率下限": f"{p.ma20_3d_slope_threshold:.1%}",
            },
            "V5.2分层仓位": {
                "单票总预算": f"{p.total_budget:,.0f}",
                "首次买入": f"{p.total_budget*p.first_entry_pct:,.0f}({p.first_entry_pct:.0%})",
                "MA5回调加仓": f"{p.ma5_add_amount:,.0f}（最多1次，触发后切管理阶段）",
                "MA10回调加仓": f"{p.ma10_add_amount:,.0f}（最多1次，需F4+F5）",
                "MA20回调加仓": f"{p.ma20_add_amount:,.0f}（最多1次，需F4+F5）",
                "MA5回补": f"{p.ma5_buyback_amount:,.0f}",
            },
            "V5.2止损": {
                "首次7%回撤": f"卖30%（获利后红柱替代）",
                "加仓止损": f"-{p.add_stop_pct:.0%}硬止损（获利后红柱替代）",
                "MA5翻滚减仓": f"周C<周MA5减{p.ma5_manage_pct:.0%}",
                "全清A": "蓝金属柱+蓝柱Open>首根周K O",
                "全清B": "无蓝柱+周C<min(首根周K O,前一周C)",
            },
            "分拨止盈": [
                f"+{round((m-1)*100)}%卖{round(pct*100)}%"
                for m, pct in p.profit_tiers
            ],
            "资金管理": {
                "最低买入现金": f"{p.min_cash_to_buy:,.0f}",
                "首仓金额": f"{p.fixed_per_stock:,.0f}",
            },
        }


def _pair_trades_fifo(trades):
    """FIFO 买卖配对"""
    buy_queue = {}
    closed = []
    for t in trades:
        if t.action == "buy":
            buy_queue.setdefault(t.code, []).append([t, t.shares])
        elif t.action == "sell":
            if t.code not in buy_queue or not buy_queue[t.code]:
                continue
            sell_rem = t.shares
            while sell_rem > 0 and buy_queue[t.code]:
                buy_rec, buy_rem = buy_queue[t.code][0]
                if buy_rem <= sell_rem:
                    buy_queue[t.code].pop(0)
                    matched = buy_rem
                    sell_rem -= buy_rem
                else:
                    buy_queue[t.code][0][1] -= sell_rem
                    matched = sell_rem
                    sell_rem = 0
                closed.append((buy_rec, t, matched))

    open_pos = []
    for code, buys in buy_queue.items():
        for buy_rec, remaining in buys:
            open_pos.append((buy_rec, remaining))
    closed.sort(key=lambda x: x[0].date)
    return closed, open_pos


def _force_liquidate(open_positions, end_date, daily_enhanced_path, code_prefix_map):
    """阶段3：按回测结束日收盘价强制清仓所有未平仓。"""
    if not open_positions:
        return [], 0.0

    full_df = pd.read_pickle(daily_enhanced_path)
    full_df["date"] = full_df["date"].astype(str)

    needed_codes = set(buy_rec.code for buy_rec, _ in open_positions)
    needed_raw = set()
    code_to_raw = {}
    code_set = set(full_df["code"].unique())
    for code in needed_codes:
        for prefix in ["SH", "SZ", "BJ"]:
            raw = f"{prefix}{code}"
            if raw in code_set:
                needed_raw.add(raw)
                code_to_raw[code] = raw
                break

    end_rows = full_df[(full_df["code"].isin(needed_raw)) & (full_df["date"] == end_date)]
    price_map = {}
    for code, raw in code_to_raw.items():
        row = end_rows[end_rows["code"] == raw]
        if not row.empty:
            price_map[code] = float(row.iloc[0]["Close"])

    liquidations = []
    total_pnl = 0.0
    for buy_rec, remaining in open_positions:
        code = buy_rec.code
        sell_price = price_map.get(code)
        if sell_price is None:
            continue
        pnl = (sell_price - buy_rec.price) * remaining
        hold_days = (pd.Timestamp(end_date) - pd.Timestamp(buy_rec.date)).days
        total_pnl += pnl
        liquidations.append((
            buy_rec,
            TradeRecord(
                action="sell", code=code, date=end_date,
                price=round(sell_price, 2), shares=remaining,
                amount=round(sell_price * remaining, 2),
                commission=0.0,
                pnl=pnl, hold_days=hold_days,
                reason="回测结束清仓",
            ),
            remaining,
        ))

    return liquidations, total_pnl


def _export_trades_to_redis(closed_trades, open_positions, code_prefix_map, version=STRATEGY_VERSION,
                           redis_prefix="bt_trade_weekly_metal:"):
    """将回测交易导出到 Redis。"""
    import json
    try:
        import redis
        r = redis.Redis(host="localhost", port=6379, db=0, decode_responses=True)
        r.ping()
    except Exception as e:
        print(f"[Redis] 连接失败: {e}")
        return {}

    old_keys = r.keys(f"{redis_prefix}*")
    if old_keys:
        r.delete(*old_keys)

    code_buys = defaultdict(dict)
    code_sells = defaultdict(list)

    # ── 第一遍：收集所有买入记录（含 open_positions 中的未配对买入）──
    for buy_rec, sell_rec, matched_shares in closed_trades:
        code = buy_rec.code
        buy_key = (str(buy_rec.date), buy_rec.price)
        if buy_key not in code_buys[code]:
            code_buys[code][buy_key] = {
                "date": str(buy_rec.date),
                "price": round(buy_rec.price, 2),
                "type": "buy",
                "sub_type": "buy",
                "reason": buy_rec.reason if buy_rec.reason else f"周线做多金属红K线({version})",
                "reason_detail": buy_rec.reason_detail if buy_rec.reason_detail else {},
                "total_shares": buy_rec.shares,
            }
    for buy_rec, remaining in (open_positions or []):
        code = buy_rec.code
        buy_key = (str(buy_rec.date), buy_rec.price)
        if buy_key not in code_buys[code]:
            code_buys[code][buy_key] = {
                "date": str(buy_rec.date),
                "price": round(buy_rec.price, 2),
                "type": "buy",
                "sub_type": "buy",
                "reason": buy_rec.reason if buy_rec.reason else f"周线做多金属红K线({version})",
                "reason_detail": buy_rec.reason_detail if buy_rec.reason_detail else {},
                "total_shares": buy_rec.shares,
            }

    # ── 第二遍：输出卖出，lot 级买入信息优先（_sell_from_lot 写入）──
    for buy_rec, sell_rec, matched_shares in closed_trades:
        code = buy_rec.code
        buy_key = (str(buy_rec.date), buy_rec.price)

        eff_buy_date = sell_rec.lot_buy_date or str(buy_rec.date)
        eff_buy_price = sell_rec.lot_buy_price if sell_rec.lot_buy_price > 0 else buy_rec.price
        ret_pct = (sell_rec.price - eff_buy_price) / eff_buy_price * 100 if eff_buy_price > 0 else 0
        buy_entry = code_buys[code].get(buy_key, {})
        sell_sub = "sub" if matched_shares < buy_entry.get("total_shares", 0) else "sell"
        reason = str(sell_rec.reason) if sell_rec.reason else f"周线做空金属蓝K线({version})"

        code_sells[code].append({
            "date": str(sell_rec.date),
            "price": round(sell_rec.price, 2),
            "type": "sell",
            "sub_type": sell_sub,
            "reason": reason,
            "reason_detail": str(sell_rec.reason_detail) if sell_rec.reason_detail else "",
            "pnl_pct": round(ret_pct, 2),
            "hold_days": sell_rec.hold_days,
            "matched_shares": matched_shares,
            "buy_date": eff_buy_date,
            "buy_price": round(eff_buy_price, 2),
        })

    stats = {"stocks": 0, "buys": 0, "sells": 0}
    all_codes = sorted(set(list(code_buys.keys()) + list(code_sells.keys())))
    for code in all_codes:
        entries = list(code_buys[code].values()) + code_sells.get(code, [])
        entries.sort(key=lambda x: (x["date"], 0 if x["type"] == "buy" else 1))
        prefix = code_prefix_map.get(code, "SH")
        redis_key = f"{redis_prefix}{prefix}{code}"
        r.set(redis_key, json.dumps(entries, ensure_ascii=False))
        stats["stocks"] += 1
        stats["buys"] += len(code_buys[code])
        stats["sells"] += len(code_sells.get(code, []))

    r.set(f"{redis_prefix}stock_list", json.dumps(all_codes, ensure_ascii=False))
    return stats


def _update_stock_list_js(closed_trades, code_prefix_map, version=STRATEGY_VERSION):
    """更新 kline-web 自选股列表 strategy-b-stocks.js"""
    import json
    import re

    _STOCK_LIST_JS = os.path.join(_PROJECT_ROOT, "回测", "display", "kline-web", "js", "data", "strategy-b-stocks.js")
    _STOCK_NAME_JS = os.path.join(_PROJECT_ROOT, "回测", "display", "kline-web", "js", "data", "stock-name-dictionary.js")
    _INDEX_HTML = os.path.join(_PROJECT_ROOT, "回测", "display", "kline-web", "index.html")

    codes_set = set()
    for buy_rec, _, _ in closed_trades:
        codes_set.add(buy_rec.code)

    names = {}
    if os.path.exists(_STOCK_NAME_JS):
        with open(_STOCK_NAME_JS, "r", encoding="utf-8") as f:
            content = f.read()
            for m in re.finditer(r"'(\d+)':\s*'([^']*)'", content):
                names[m.group(1)] = m.group(2)

    stocks = [{"code": c, "name": names.get(c, "")} for c in sorted(codes_set)]

    js = (
        "// 自选股列表 (由 weekly_bullish_metal_strategy.py 自动生成)\n"
        f"// 版本: {version} | 股票: {len(stocks)} 只\n"
        "(function() {\n"
        "  var s = " + json.dumps(stocks, ensure_ascii=False) + ";\n"
        '  localStorage.setItem("stockList", JSON.stringify(s));\n'
        '  console.log("自选股已更新: " + s.length + " 只回测股票");\n'
        "})();\n"
    )
    with open(_STOCK_LIST_JS, "w", encoding="utf-8") as f:
        f.write(js)

    if os.path.exists(_INDEX_HTML):
        with open(_INDEX_HTML, "r", encoding="utf-8") as f:
            html = f.read()
        ts = datetime.now().strftime("%Y%m%d%H%M%S")
        new_html, n = re.subn(
            r'strategy-b-stocks\.js\?v=[^"\']*',
            f'strategy-b-stocks.js?v={ts}',
            html,
        )
        if n > 0:
            with open(_INDEX_HTML, "w", encoding="utf-8") as f:
                f.write(new_html)


_HISTORY_PATH = os.path.join(_PROJECT_ROOT, "reports", "backtest_history.json")
_BACKUP_DIR = os.path.join(_PROJECT_ROOT, "reports", "backups")


def _get_next_sub_version(major_version):
    """从备份目录获取下一个子版本号（从1开始自增）"""
    if not os.path.exists(_BACKUP_DIR):
        return 1
    existing = [f for f in os.listdir(_BACKUP_DIR) if f.startswith(f"{major_version}_")]
    if not existing:
        return 1
    nums = []
    for f in existing:
        try:
            nums.append(int(f.split("_")[1]))
        except (ValueError, IndexError):
            pass
    return max(nums) + 1 if nums else 1


def _save_strategy_backup(major_version, sub_version, params, config_summary):
    """保存策略参数快照到 backups/ 目录"""
    os.makedirs(_BACKUP_DIR, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"{major_version}_{sub_version:03d}_{ts}.json"
    filepath = os.path.join(_BACKUP_DIR, filename)

    backup = {
        "策略大版本": major_version,
        "策略小版本": sub_version,
        "备份时间": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "参数": dataclasses.asdict(params),
        "配置摘要": config_summary,
    }
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(backup, f, ensure_ascii=False, indent=2)
    return filepath


def _save_backtest_history(version, start_date, end_date, closed_trades, total_commission,
                           config_summary, elapsed_seconds):
    """将本次回测结果追加到历史记录文件，用于后续对比。"""
    total_closed = len(closed_trades)
    if total_closed == 0:
        return

    total_win = sum(1 for _, s, _ in closed_trades if s.pnl > 0)
    total_loss = total_closed - total_win
    total_pnl = sum(s.pnl for _, s, _ in closed_trades)
    pnl_list = [s.pnl for _, s, _ in closed_trades]
    hold_days = [s.hold_days for _, s, _ in closed_trades if s.hold_days > 0]

    reason_stats = {}
    for _, s, _ in closed_trades:
        r = str(s.reason)
        if r not in reason_stats:
            reason_stats[r] = {"count": 0, "pnl": 0.0}
        reason_stats[r]["count"] += 1
        reason_stats[r]["pnl"] += s.pnl

    record = {
        "时间": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "版本": version,
        "回测区间": f"{start_date} → {end_date}",
        "初始资金": 1_000_000,
        "单票金额": 100_000,
        "总交易": total_closed,
        "盈利笔数": total_win,
        "亏损笔数": total_loss,
        "胜率": round(total_win / total_closed * 100, 1),
        "总盈亏": round(total_pnl, 0),
        "手续费": round(total_commission, 0),
        "最大单笔盈利": round(max(pnl_list), 0),
        "最大单笔亏损": round(min(pnl_list), 0),
        "平均持仓天": round(sum(hold_days) / len(hold_days), 0) if hold_days else 0,
        "最长持仓天": max(hold_days) if hold_days else 0,
        "最短持仓天": min(hold_days) if hold_days else 0,
        "卖出原因分布": reason_stats,
        "策略配置": config_summary,
        "耗时秒": round(elapsed_seconds, 0),
    }

    history = []
    if os.path.exists(_HISTORY_PATH):
        try:
            with open(_HISTORY_PATH, "r", encoding="utf-8") as f:
                history = json.load(f)
        except (json.JSONDecodeError, IOError):
            history = []

    history.append(record)
    with open(_HISTORY_PATH, "w", encoding="utf-8") as f:
        json.dump(history, f, ensure_ascii=False, indent=2)


def _export_trades_to_excel(closed_trades, code_prefix_map, version=STRATEGY_VERSION,
                            strategy_config=None, sub_version=None):
    """导出交易记录到 Excel（含策略配置页 + 回测对比页）。"""
    rows = []
    for buy_rec, sell_rec, matched_shares in closed_trades:
        eff_buy_price = sell_rec.lot_buy_price if sell_rec.lot_buy_price > 0 else buy_rec.price
        eff_buy_date = sell_rec.lot_buy_date or str(buy_rec.date)
        ret_pct = (sell_rec.price - eff_buy_price) / eff_buy_price * 100 if eff_buy_price > 0 else 0
        rows.append({
            "股票代码": buy_rec.code,
            "买入日期": eff_buy_date,
            "买入价": round(eff_buy_price, 2),
            "卖出日期": str(sell_rec.date),
            "卖出价": round(sell_rec.price, 2),
            "盈亏%": round(ret_pct, 2),
            "持仓天数": sell_rec.hold_days,
            "卖出原因": str(sell_rec.reason) if sell_rec.reason else "",
            "匹配股数": matched_shares,
            "总买入股数": buy_rec.shares,
        })

    if not rows:
        print("  无交易记录，跳过Excel导出")
        return None

    df = pd.DataFrame(rows)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(_PROJECT_ROOT, "reports", f"金属{version}_交易记录_{ts}.xlsx")

    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name="交易明细", index=False)

        # ── 按股票汇总（含盈亏金额分析） ──
        stock_stats = {}
        for buy_rec, sell_rec, matched_shares in closed_trades:
            code = buy_rec.code
            pnl = sell_rec.pnl  # 净利润
            eff_buy_price2 = sell_rec.lot_buy_price if sell_rec.lot_buy_price > 0 else buy_rec.price
            ret_pct = (sell_rec.price - eff_buy_price2) / eff_buy_price2 * 100 if eff_buy_price2 > 0 else 0
            if code not in stock_stats:
                stock_stats[code] = {
                    "买入次数": 0, "盈利次数": 0, "亏损次数": 0,
                    "总盈亏金额": 0.0, "总盈亏%": 0.0,
                    "最大单笔盈利": -1e9, "最大单笔亏损": 1e9,
                }
            s = stock_stats[code]
            s["买入次数"] += 1
            s["总盈亏金额"] += pnl
            s["总盈亏%"] += ret_pct
            if pnl > 0:
                s["盈利次数"] += 1
                s["最大单笔盈利"] = max(s["最大单笔盈利"], pnl)
            else:
                s["亏损次数"] += 1
                s["最大单笔亏损"] = min(s["最大单笔亏损"], pnl)

        summary_rows = []
        for code, s in stock_stats.items():
            total = s["买入次数"]
            summary_rows.append({
                "股票代码": code,
                "买入次数": total,
                "盈利次数": s["盈利次数"],
                "亏损次数": s["亏损次数"],
                "胜率": f"{s['盈利次数']/max(total,1)*100:.1f}%",
                "总盈亏金额": round(s["总盈亏金额"], 0),
                "总盈亏%": round(s["总盈亏%"], 2),
                "平均每笔盈亏": round(s["总盈亏金额"] / max(total, 1), 0),
                "最大单笔盈利": round(s["最大单笔盈利"], 0) if s["最大单笔盈利"] > -1e9 else 0,
                "最大单笔亏损": round(s["最大单笔亏损"], 0) if s["最大单笔亏损"] < 1e9 else 0,
            })
        summary_df = pd.DataFrame(summary_rows).sort_values("总盈亏金额", ascending=False)
        summary_df.to_excel(writer, sheet_name="按股票汇总", index=False)

        # ── Sheet3: 策略配置 ──
        if strategy_config:
            cfg_rows = []
            for section, items in strategy_config.items():
                if isinstance(items, dict):
                    for k, v in items.items():
                        cfg_rows.append({"分类": section, "参数项": k, "值": str(v)})
                elif isinstance(items, list):
                    for i, v in enumerate(items, 1):
                        cfg_rows.append({"分类": section, "参数项": f"第{i}档", "值": str(v)})
                else:
                    cfg_rows.append({"分类": section, "参数项": "", "值": str(items)})
            cfg_df = pd.DataFrame(cfg_rows)
            cfg_df.to_excel(writer, sheet_name="策略配置", index=False)

        # ── Sheet4: 版本信息 ──
        version_rows = [{
            "策略大版本": version,
            "策略小版本": f"{sub_version:03d}" if sub_version else "—",
            "回测时间": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }]
        pd.DataFrame(version_rows).to_excel(writer, sheet_name="版本信息", index=False)

        # ── Sheet5: 回测结果对比（最近N次） ──
        history = []
        if os.path.exists(_HISTORY_PATH):
            try:
                with open(_HISTORY_PATH, "r", encoding="utf-8") as f:
                    history = json.load(f)
            except (json.JSONDecodeError, IOError):
                history = []

        if history:
            compare_rows = []
            for h in history[-10:]:  # 最近10次
                compare_rows.append({
                    "时间": h.get("时间", ""),
                    "版本": h.get("版本", ""),
                    "回测区间": h.get("回测区间", ""),
                    "总交易": h.get("总交易", ""),
                    "胜率(%)": h.get("胜率", ""),
                    "总盈亏": h.get("总盈亏", ""),
                    "手续费": h.get("手续费", ""),
                    "最大单笔盈利": h.get("最大单笔盈利", ""),
                    "最大单笔亏损": h.get("最大单笔亏损", ""),
                    "平均持仓天": h.get("平均持仓天", ""),
                    "耗时秒": h.get("耗时秒", ""),
                })
            cmp_df = pd.DataFrame(compare_rows)
            cmp_df.to_excel(writer, sheet_name="回测结果对比", index=False)

        # ── Sheet5: 盈亏集中度分析 ──
        pnl_list = [s.pnl for _, s, _ in closed_trades]
        pnl_sorted = sorted(closed_trades, key=lambda x: x[1].pnl)

        total_win = sum(s.pnl for _, s, _ in closed_trades if s.pnl > 0)
        total_loss = sum(s.pnl for _, s, _ in closed_trades if s.pnl < 0)

        def _build_concentration(trades_sorted, total, is_loss):
            rows = []
            n = len(trades_sorted)
            for pct_label in ["10%", "20%", "30%", "50%"]:
                pct_val = {"10%": 0.10, "20%": 0.20, "30%": 0.30, "50%": 0.50}[pct_label]
                k = max(1, int(n * pct_val))
                subset = trades_sorted[:k]
                subset_pnl = sum(s.pnl for _, s, _ in subset)
                ratio = subset_pnl / total * 100 if total != 0 else 0
                rows.append({
                    "分位": f"{'亏损' if is_loss else '盈利'}TOP{pct_label}",
                    "交易数": k,
                    "盈亏合计": round(subset_pnl, 0),
                    f"占{'总亏损' if is_loss else '总盈利'}比例": f"{ratio:.1f}%",
                })
            return rows

        if pnl_sorted:
            loss_trades = [(b, s, m) for b, s, m in pnl_sorted if s.pnl < 0]
            win_trades = [(b, s, m) for b, s, m in reversed(pnl_sorted) if s.pnl > 0]
            conc_rows = _build_concentration(loss_trades, total_loss, True) + \
                        _build_concentration(win_trades, total_win, False)
            conc_rows.append({"分位": "总计", "交易数": len(pnl_sorted),
                              "盈亏合计": round(sum(pnl_list), 0),
                              "占亏损/盈利比例": ""})
            conc_df = pd.DataFrame(conc_rows)
            conc_df.to_excel(writer, sheet_name="盈亏集中度分析", index=False)

        # ── Sheet6: 卖出原因分析 ──
        reason_data = defaultdict(lambda: {"count": 0, "pnl": 0.0, "pnl_pct_list": [],
                                           "hold_days_list": [], "wins": 0})
        for b, s, _ in closed_trades:
            r = str(s.reason)
            ret_pct = (s.price - b.price) / b.price * 100 if b.price > 0 else 0
            reason_data[r]["count"] += 1
            reason_data[r]["pnl"] += s.pnl
            reason_data[r]["pnl_pct_list"].append(ret_pct)
            reason_data[r]["hold_days_list"].append(s.hold_days)
            if s.pnl > 0:
                reason_data[r]["wins"] += 1

        reason_rows = []
        for reason, st in sorted(reason_data.items(), key=lambda x: -x[1]["count"]):
            hold_days = st["hold_days_list"]
            reason_rows.append({
                "卖出原因": reason,
                "笔数": st["count"],
                "盈亏总额": round(st["pnl"], 0),
                "平均盈亏": round(st["pnl"] / st["count"], 0) if st["count"] > 0 else 0,
                "平均持仓天": round(sum(hold_days) / len(hold_days), 0) if hold_days else 0,
                "胜率": f"{st['wins'] / st['count'] * 100:.1f}%" if st["count"] > 0 else "0%",
            })
        reason_df = pd.DataFrame(reason_rows)
        reason_df.to_excel(writer, sheet_name="原因分析", index=False)

        # ── Sheet7-10: TOP20 排行榜 ──
        def _top20_rows(trades_subset, sort_key, ascending):
            sorted_trades = sorted(trades_subset, key=sort_key, reverse=not ascending)
            r = []
            for b, s, m in sorted_trades[:20]:
                ret_pct = (s.price - b.price) / b.price * 100 if b.price > 0 else 0
                r.append({
                    "股票代码": b.code,
                    "买入日期": str(b.date),
                    "买入价": round(b.price, 2),
                    "卖出日期": str(s.date),
                    "卖出价": round(s.price, 2),
                    "盈亏%": round(ret_pct, 2),
                    "盈亏金额": round(s.pnl, 0),
                    "持仓天数": s.hold_days,
                    "卖出原因": str(s.reason) if s.reason else "",
                })
            return r

        win_trades = [(b, s, m) for b, s, m in closed_trades if s.pnl > 0]
        loss_trades = [(b, s, m) for b, s, m in closed_trades if s.pnl < 0]

        if win_trades:
            pd.DataFrame(_top20_rows(win_trades, lambda x: x[1].pnl, False)) \
                .to_excel(writer, sheet_name="获利金额TOP20", index=False)
            pd.DataFrame(_top20_rows(win_trades, lambda x: (x[1].price - x[0].price) / x[0].price, False)) \
                .to_excel(writer, sheet_name="获利百分比TOP20", index=False)

        if loss_trades:
            pd.DataFrame(_top20_rows(loss_trades, lambda x: x[1].pnl, True)) \
                .to_excel(writer, sheet_name="亏损金额TOP20", index=False)
            pd.DataFrame(_top20_rows(loss_trades, lambda x: (x[1].price - x[0].price) / x[0].price, True)) \
                .to_excel(writer, sheet_name="亏损百分比TOP20", index=False)

        # ── 盈亏分布图（嵌入 Excel） ──
        try:
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            import numpy as np
            from io import BytesIO
            from openpyxl import load_workbook
            from openpyxl.drawing.image import Image as XLImage

            pnl_arr = np.array([s.pnl for _, s, _ in closed_trades])

            fig, ax = plt.subplots(figsize=(12, 6))
            colors = ["#d62728" if x < 0 else "#2ca02c" for x in pnl_arr]
            bins = np.histogram_bin_edges(pnl_arr, bins=50)
            ax.hist(pnl_arr, bins=bins, color="#2ca02c", alpha=0.7, edgecolor="white")
            # Overlay negative bars in red
            neg_bins = [b for b in bins if b < 0] + [0]
            ax.hist(pnl_arr[pnl_arr < 0], bins=neg_bins, color="#d62728", alpha=0.8, edgecolor="white")
            ax.axvline(0, color="black", linewidth=1, linestyle="--")
            ax.set_xlabel("PnL (yuan)", fontsize=12)
            ax.set_ylabel("Trades", fontsize=12)
            ax.set_title(f"PnL Distribution ({version} | {len(closed_trades)} trades)", fontsize=14)
            # 统计标注
            stats_text = (
                f"Total: {len(closed_trades)}\n"
                f"Win: {sum(1 for _,s,_ in closed_trades if s.pnl>0)}\n"
                f"Loss: {sum(1 for _,s,_ in closed_trades if s.pnl<0)}\n"
                f"Net PnL: {sum(s.pnl for _,s,_ in closed_trades):+,.0f}"
            )
            ax.text(0.02, 0.95, stats_text, transform=ax.transAxes, fontsize=10,
                    verticalalignment="top", fontfamily="monospace",
                    bbox=dict(boxstyle="round", facecolor="wheat", alpha=0.5))
            fig.tight_layout()

            # 保存到内存
            img_buf = BytesIO()
            fig.savefig(img_buf, dpi=150, format="png")
            plt.close(fig)
            img_buf.seek(0)

            # 嵌入到 Excel 新 sheet
            wb = load_workbook(path)
            ws = wb.create_sheet("盈亏分布图")
            img = XLImage(img_buf)
            img.width = 960
            img.height = 480
            ws.add_image(img, "B2")
            wb.save(path)
            print(f"  盈亏分布图已嵌入 Excel")
        except Exception as e:
            print(f"  盈亏分布图嵌入失败: {e}")

    return path


def _run_backtest(strategy, version, redis_prefix):
    """通用回测执行入口 — V5.1/V5.3 共用"""
    START_DATE = "2024-01-01"
    END_DATE = "2026-04-30"
    INITIAL_CASH = 1_000_000
    COMMISSION = 0.00075
    N_JOBS = 10

    _REPORTS_DIR = os.path.join(_PROJECT_ROOT, "reports")
    os.makedirs(_REPORTS_DIR, exist_ok=True)
    LOG_PATH = os.path.join(_REPORTS_DIR, f"weekly_bullish_metal_{version}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log")

    def log_print(*args, **kwargs):
        import builtins
        text = " ".join(str(a) for a in args)
        builtins.print(text, **kwargs)
        with open(LOG_PATH, "a", encoding="utf-8") as _f:
            end = kwargs.get("end", "\n")
            _f.write(text + end)

    t_start = datetime.now()

    FIXED_PER_STOCK = 100_000

    log_print("=" * 60)
    log_print(f"  周线做多金属K线策略 ({version}) — 回测")
    log_print("=" * 60)
    log_print(f"日志文件: {LOG_PATH}")
    log_print(f"回测区间: {START_DATE} → {END_DATE}")
    log_print(f"初始资金: {INITIAL_CASH:,.0f}")
    log_print(f"单票金额: {FIXED_PER_STOCK:,.0f}")
    log_print(f"手续费:   {COMMISSION*100:.3f}% 单边")

    # ── 加载股票列表 ──
    log_print(f"\n加载股票数据...")
    code_prefix_map = {}
    if os.path.exists(_PICKLE_PATH):
        full_df = pd.read_pickle(_PICKLE_PATH)
        raw_codes = full_df["code"].unique()
        for rc in raw_codes:
            short = rc[-6:]
            prefix = rc[:2] if rc[:2] in ("SH", "SZ", "BJ") else ("SH" if short.startswith("6") else "SZ")
            code_prefix_map[short] = prefix
        codes = sorted(set(code_prefix_map.keys()))
        log_print(f"  从缓存加载: {len(codes)} 只")
    else:
        import glob
        tdx_dir = r"C:\tool\Tdx MPV V1.24++\T0002\export\1day"
        files = glob.glob(os.path.join(tdx_dir, "*.csv"))
        codes = sorted([os.path.splitext(os.path.basename(f))[0] for f in files])
        for c in codes:
            code_prefix_map[c] = "SH" if c.startswith("6") else ("BJ" if c.startswith("9") else "SZ")
        log_print(f"  从 TDX 目录扫描: {len(codes)} 只")

    # ── 阶段1：全量回测 ──
    log_print(f"\n{'=' * 60}")
    log_print(f"[阶段1] 全量回测: {len(codes)} 只, {N_JOBS}进程并行")
    log_print("=" * 60)

    # ── 打印策略完整配置 ──
    cfg = strategy.config_summary()
    log_print(f"\n策略配置 (V{cfg['version']}):")
    log_print(f"  [买入条件]")
    for k, v in cfg["买入条件"].items():
        log_print(f"    {k}: {v}")
    log_print(f"  [买入过滤]")
    for k, v in cfg["买入过滤"].items():
        log_print(f"    {k}: {v}")
    log_print(f"  [分拨止盈]")
    for t in cfg["分拨止盈"]:
        log_print(f"    {t}")
    for section_key in cfg:
        if "三线止损" in section_key:
            log_print(f"  [{section_key}]")
            for k, v in cfg[section_key].items():
                log_print(f"    {k}: {v}")
            break
    log_print(f"  [资金管理]")
    for k, v in cfg["资金管理"].items():
        log_print(f"    {k}: {v}")

    engine = BacktestEngine(verbose=False, n_jobs=N_JOBS, log_file=LOG_PATH)
    engine.set_strategy(strategy)
    engine.set_cash(INITIAL_CASH)
    engine.set_commission(COMMISSION)
    engine.set_fixed_per_stock(FIXED_PER_STOCK)
    if strategy._p.first_entry_amount > 0:
        engine.risk["first_entry_amount"] = strategy._p.first_entry_amount
    engine.set_min_cash_to_buy(strategy._p.min_cash_to_buy)
    engine.set_date_range(START_DATE, END_DATE)
    engine.set_position_mgmt(True)
    engine.set_lot_stop(False)
    engine.stock_codes = codes

    result = engine.run()
    all_trades = result.trades
    total_commission = result.total_commission
    n_sigs = sum(1 for t in all_trades if t.action == "buy")
    n_sells = sum(1 for t in all_trades if t.action == "sell")
    elapsed = (datetime.now() - t_start).total_seconds()
    log_print(f"\n  阶段1完成: {n_sigs}买/{n_sells}卖 | {elapsed:.0f}s")

    # ── 交易配对 ──
    closed_trades, open_positions = _pair_trades_fifo(all_trades)

    # 阶段1统计
    stage1_def = [(b, s, m) for b, s, m in closed_trades if "金属防线止损" in str(s.reason)]
    log_print(f"  阶段1 金属防线止损: {len(stage1_def)}笔, PnL {sum(s.pnl for _,s,_ in stage1_def):+,.0f}")

    # ── 阶段2：日线防线止损修正 ──
    t_correct_start = datetime.now()
    from bt_framework.examples.post_correct_defense import correct_defense_stops
    closed_trades, correction_stats = correct_defense_stops(closed_trades, _DAILY_ENHANCED_PATH)
    t_correct = (datetime.now() - t_correct_start).total_seconds()
    log_print(f"\n[阶段2] 日线防线止损修正完成 ({t_correct:.1f}s)")
    log_print(f"  防线止损笔数: {correction_stats['total_defense_sells']}, "
              f"修正: {correction_stats['corrected']} 笔, "
              f"平均提前: {correction_stats.get('avg_days_advanced', 0)} 天")

    # ── 阶段3：强制清仓 ──
    log_print(f"\n[阶段3] 强制清仓...")
    if open_positions:
        liquidations, liquidation_pnl = _force_liquidate(
            open_positions, END_DATE, _DAILY_ENHANCED_PATH, code_prefix_map
        )
        log_print(f"  清仓: {len(liquidations)} 笔, 盈亏 {liquidation_pnl:+,.0f}元")
        for buy_rec, sell_rec, matched in liquidations:
            log_print(f"    {buy_rec.code} {buy_rec.date} 买入 → {END_DATE} 清仓 "
                      f"{matched}股 @{sell_rec.price} PnL {sell_rec.pnl:+,.0f}")
        closed_trades.extend(liquidations)
        open_positions = []
        log_print(f"  清仓后总交易: {len(closed_trades)}笔")
    else:
        liquidation_pnl = 0.0
        log_print(f"  无需清仓，全部已平仓")

    # ── 最终统计 ──
    Summary = namedtuple("Summary", "start_cash end_value total_return_pct annual_return_pct "
                         "total_trades max_drawdown_pct max_drawdown_days total_commission")

    log_print(f"\n{'=' * 60}")
    log_print(f"  {version} 最终回测结果")
    log_print("=" * 60)

    total_closed = len(closed_trades)
    if total_closed > 0:
        total_win = sum(1 for _, s, _ in closed_trades if s.pnl > 0)
        total_loss = total_closed - total_win
        win_rate = total_win / total_closed * 100
        total_pnl = sum(s.pnl for _, s, _ in closed_trades)
        pnl_list = [s.pnl for _, s, _ in closed_trades]
        hold_days = [s.hold_days for _, s, _ in closed_trades if s.hold_days > 0]
        avg_hold = sum(hold_days) / len(hold_days) if hold_days else 0

        log_print(f"\n  交易统计:")
        log_print(f"  总交易: {total_closed}笔 | 盈利: {total_win} | 亏损: {total_loss} | 胜率: {win_rate:.1f}%")
        log_print(f"  总盈亏: {total_pnl:+,.0f}元 | 手续费: {total_commission:,.0f}元")
        log_print(f"  最大单笔盈利: {max(pnl_list):+,.0f}元 | 最大单笔亏损: {min(pnl_list):+,.0f}元")
        log_print(f"  平均持仓: {avg_hold:.0f}天 | 最短: {min(hold_days)}天 | 最长: {max(hold_days)}天")

        # 卖出原因分布
        log_print(f"\n  卖出原因分布:")
        reason_stats = defaultdict(lambda: {"count": 0, "pnl": 0.0})
        for _, s, _ in closed_trades:
            reason_stats[s.reason]["count"] += 1
            reason_stats[s.reason]["pnl"] += s.pnl
        for reason, st in sorted(reason_stats.items(), key=lambda x: -x[1]["count"]):
            sign = "+" if st["pnl"] > 0 else ""
            log_print(f"    {reason}: {st['count']}笔, 盈亏{sign}{st['pnl']:,.0f}元")

        # 月度分布
        log_print(f"\n  月度分布:")
        monthly = defaultdict(lambda: {"count": 0, "pnl": 0.0})
        for _, s, _ in closed_trades:
            m = s.date[:7]
            monthly[m]["count"] += 1
            monthly[m]["pnl"] += s.pnl
        for m in sorted(monthly.keys()):
            st = monthly[m]
            sign = "+" if st["pnl"] > 0 else ""
            log_print(f"    {m}: {st['count']}笔, 盈亏{sign}{st['pnl']:,.0f}元")

        # 交易明细 (前20 + 后20)
        log_print(f"\n  交易明细 (前20 + 后20):")
        log_print(f"  {'代码':<10s} {'买入':<12s} {'卖出':<12s} {'持仓天':>6s} {'收益%':>8s} {'盈亏':>10s} {'卖出原因':<30s}")
        log_print(f"  {'-' * 90}")
        show = list(closed_trades[:20])
        if total_closed > 40:
            show += closed_trades[-20:]
        for b, s, matched in show:
            ret_pct = (s.price - b.price) / b.price * 100
            log_print(f"  {b.code:<10s} {str(b.date):<12s} {str(s.date):<12s} "
                      f"{s.hold_days:>6d} {ret_pct:>+7.2f}% {s.pnl:>+10,.0f} {s.reason:<30s}")
        if total_closed > 40:
            log_print(f"  ... 中间省略 {total_closed - 40} 笔")

    else:
        total_pnl = 0.0
        log_print("\n  无已平仓交易")

    # ── V4 → V5 对比 ──
    log_print(f"\n{'=' * 60}")
    log_print(f"  V4 → V5 策略变更对比")
    log_print("=" * 60)
    log_print(f"  | 变更项 | V4 | V5 |")
    log_print(f"  |--------|----|----|")
    log_print(f"  | MA5上行 | 必须 | 删除 |")
    log_print(f"  | 日线MA结构过滤 | 无 | MA60 3天非降 + MA20>MA60 + MA20 3天非降 |")
    log_print(f"  | Close偏离MA60上限 | 20% | 50% |")
    log_print(f"  | 周涨幅范围 | 15%~30% | 10%~35% |")
    log_print(f"  | 路径3(MA5+MA10双穿越) | 无 | MA20>MA60+两者上行+双穿越 |")
    log_print(f"  | 路径4(四线全穿) | 无 | 四线全穿+突破力度>下影 |")

    # ── 策略备份 + 子版本号 ──
    sub_version = _get_next_sub_version(version)
    backup_path = _save_strategy_backup(version, sub_version, strategy._p, cfg)
    log_print(f"\n  策略备份: {backup_path}")
    log_print(f"  版本号: {version}_{sub_version:03d}")

    # ── 保存回测历史 ──
    total_elapsed = (datetime.now() - t_start).total_seconds()
    _save_backtest_history(version, START_DATE, END_DATE, closed_trades,
                           total_commission, cfg, total_elapsed)

    # ── 导出到 Redis + Kline-web ──
    log_print(f"\n{'=' * 60}")
    log_print("  导出到 Kline-Web")
    log_print("=" * 60)
    excel_path = None
    if closed_trades:
        redis_stats = _export_trades_to_redis(closed_trades, open_positions, code_prefix_map,
                                              version=version, redis_prefix=redis_prefix)
        log_print(f"  Redis 写入: {redis_stats['stocks']} 只, {redis_stats['buys']} 买/{redis_stats['sells']} 卖")
        excel_path = _export_trades_to_excel(closed_trades, code_prefix_map, version=version,
                                             strategy_config=cfg, sub_version=sub_version)
        log_print(f"  Excel 导出: {excel_path}")
        _update_stock_list_js(closed_trades, code_prefix_map, version=version)
        log_print(f"  自选股列表已更新 (strategy-b-stocks.js)")

    log_print(f"\n总耗时: {total_elapsed:.0f}s")

    # ── 企业微信通知 ──
    if closed_trades:
        try:
            from bt_framework.wechat_notify import WechatNotify
            notify = WechatNotify(
                "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=9a456e3f-ab80-4cf7-996c-9764a1e8447f"
            )
            notify.send_backtest_result(
                result=Summary(
                    start_cash=INITIAL_CASH,
                    end_value=INITIAL_CASH + total_pnl,
                    total_return_pct=total_pnl / INITIAL_CASH * 100,
                    annual_return_pct=0,
                    total_trades=total_closed,
                    max_drawdown_pct=0,
                    max_drawdown_days=0,
                    total_commission=total_commission,
                ),
                closed_trades=closed_trades,
                open_positions=open_positions,
                start_date=START_DATE,
                end_date=END_DATE,
                excel_path=excel_path or "",
                strategy_name=f"周线做多金属K线({version})",
            )
            log_print(f"  企业微信通知: 已发送")
        except Exception as e:
            log_print(f"  企业微信通知失败: {e}")

    log_print(f"\n{'=' * 60}")
    log_print(f"  {version} 回测完成")
    log_print(f"{'=' * 60}")


def main():
    """V5.1 回测入口"""
    p = WeeklyMetalParams()
    strategy = WeeklyBullishMetalStrategy(params=p)
    _run_backtest(strategy, STRATEGY_VERSION, "bt_trade_weekly_metal:")


def main_v53():
    """V5.3 回测入口"""
    strategy = WeeklyBullishMetalStrategyV53()
    _run_backtest(strategy, STRATEGY_VERSION_V53, "bt_trade_weekly_metal_v53:")


def main_v52():
    """V5.2 回测入口"""
    strategy = WeeklyBullishMetalStrategyV52()
    _run_backtest(strategy, STRATEGY_VERSION_V52, "bt_trade_weekly_metal_v52:")


def main_v52_test():
    """V5.2 测试回测入口（每次新子版本号，独立Redis命名空间，kline-web可切换对比）"""
    sub = _get_next_sub_version(STRATEGY_VERSION_V52)
    strategy = WeeklyBullishMetalStrategyV52()
    _run_backtest(strategy, STRATEGY_VERSION_V52, f"bt_trade_weekly_metal_v52_{sub}:")


if __name__ == "__main__":
    main_v52_test()

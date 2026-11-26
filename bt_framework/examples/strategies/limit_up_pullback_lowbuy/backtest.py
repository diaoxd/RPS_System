# -*- coding: utf-8 -*-
"""
涨停回调低吸战法 —— 纯日线版（六层漏斗选股 + 日线买卖）

来源：公众号文章「高胜率！涨停回调买入战法！73%胜率、最大回撤仅6%」
落地范围（用户已确认「纯日线版」）：
  - 六层漏斗选股：全部用日线数据实现
  - 买入三重确认：只取日线可实现的「突破BOLL中轨 / 当日涨幅>2.5%」
  - 卖出六道防线：只取日线可实现的 硬止损 / 量价背离 / 动态止盈 / 时间止盈
  - 分钟级确认（30m/60m MACD 共振、分钟量、分时急跌）→ 留 TODO，后续叠加

数据口径：
  - 价格/盈亏 → 后复权价（stock_daily_houfuquan_enhanced_v2.pkl）
  - 换手率 → turnover_rate 列（2020 年起完整，回测从 2020-01-01 开始）

仓位说明（第一版简化）：
  - 采用「份额制」——每只股票独立回测，不做组合资金池/每日上限约束
  - 文章「单标30% / 最多3只 / 每日新开≤2只」属组合层约束，留待后续组合层叠加

用法：
  cd c:/tool/RPS市场分析系统
  PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback_lowbuy/backtest.py
"""
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, _PROJECT_ROOT)

import numpy as np
import pandas as pd

# ─── 路径 ─────────────────────────────────────────
PKL_PATH = os.path.join(_PROJECT_ROOT, "bt_framework", "data", "stock_daily_houfuquan_enhanced_v2.pkl")
OUT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_PATH = os.path.join(OUT_DIR, "回测结果.xlsx")

# ─── 回测范围 ─────────────────────────────────────
START_DATE = "2020-01-01"
END_DATE = "2026-10-31"
MIN_ROWS = 60                     # 少于 60 交易日跳过（需预热 MA60）
N_WORKERS = min(10, os.cpu_count() or 4)

# ─── 六层漏斗参数（来自文章） ─────────────────────
# 第一层：放量拉升期
RALLY_LOOKBACK = 18               # 过去 18 个交易日内找拉升段
RALLY_MIN_DAYS = 4                # 连续 4 日全收阳
RALLY_MIN_GAIN = 0.16             # 累计涨幅 >16%
RALLY_VOL_RATIO = 1.8             # 量能 > 前期 1.8 倍
RALLY_AMT_RATIO = 1.5             # 成交额峰值 > 前期 1.5 倍
RALLY_STRONG_DAYS = 2             # ≥2 天涨幅 >4%
RALLY_STRONG_PCT = 0.04
RALLY_MAX_DAY = 0.07              # 最大单日涨幅 >7%
RALLY_BASE_LOOKBACK = 20          # 「前期」基准 = 拉升段前 20 日均量/峰值

# 第二层：缩量回踩期
PULLBACK_MIN_DAYS = 4             # 回踩 ≥4 天
PULLBACK_MAX_DD = 0.35            # 最大回撤 <35%
PULLBACK_VOL_RATIO = 0.65         # 量能萎缩至拉升期 65% 以下
PULLBACK_DECAY = 0.85             # 后半段量 < 前半段×85%
PULLBACK_POS_LO = 0.72            # 价格位置 72%~88%
PULLBACK_POS_HI = 0.88

# 第三层：三指标共振（T-1 日）
BOLL_BAND_LO = 0.08               # BOLL 带宽 8%~25%
BOLL_BAND_HI = 0.25
RSI_N = 14                        # RSI 14 日
RSI_LO, RSI_HI = 30.0, 55.0       # RSI 30~55
RSI_RISE_DAYS = 3                 # 近 3 日回升

# 第四层：K 线形态（T-1）
KLINE_AMPLITUDE = 0.06            # 振幅 <6%
SHADOW_RATIO = 0.25               # 下影线占比 >25%
DROP_T2 = 0.05                    # T-2 跌 <5%
DROP_T1 = 0.04                    # T-1 跌 <4%
YIN_BODY = 0.03                   # 阴线实体 <3%

# 第五层：支撑与压力
SUPPORT_TOUCH = 2                 # 支撑位 ≥2 次触及
SUPPORT_TOL = 0.02                # ±2% 容差
BREAK_HIGH_RATIO = 1.05           # 拉升已突破前高 >5%

# 第六层：风险过滤
MAX_AMPLITUDE = 0.18              # 单日振幅 >18% 剔除
TURN_LO, TURN_HI = 1.0, 10.0      # T-1 换手 1%~10%
TURN_AVG_LO, TURN_AVG_HI = 2.0, 8.0  # 回踩期均换手 2%~8%
GAIN20_MAX = 0.50                 # 20 日涨幅 <50%

# ─── 买入（三重确认之日线部分） ─────────────────
BREAK_BOLL = 1.002                # 突破 BOLL 中轨 ×1.002
BUY_DAY_GAIN = 0.025              # 或当日涨幅 >2.5%

# ─── 卖出（六道防线之日线部分） ─────────────────
HARD_STOP = 0.09                  # 硬止损 -9%
DIVERG_VOL_RATIO = 0.70           # 量价背离：量 < 峰值 70%
DIVERG_PRICE_NEAR = 0.98          # 且价格接近新高（≥峰值×0.98）
TP_HIGH = 0.15                    # 动态止盈：浮盈>15% 回撤 1%
TP_MID = 0.08                     # 8%~15% 回撤 1.5%
TP_HIGH_DD, TP_MID_DD = 0.01, 0.015
TIME_TP_DAY5 = 5                  # 第 5 日收益 <5% 卖
TIME_TP_GAIN5 = 0.05
TIME_TP_DAY34 = (3, 4)            # 第 3~4 日收益 <3% 卖
TIME_TP_GAIN34 = 0.03


# ─── 指标计算（向量化，一次性算完） ─────────────────
def _rsi(close, n=14):
    """Wilder RSI"""
    close = np.asarray(close, dtype=float)
    diff = np.diff(close, prepend=close[0])
    up = np.where(diff > 0, diff, 0.0)
    dn = np.where(diff < 0, -diff, 0.0)
    # Wilder 平滑
    up_avg = pd.Series(up).ewm(alpha=1 / n, adjust=False).mean().values
    dn_avg = pd.Series(dn).ewm(alpha=1 / n, adjust=False).mean().values
    rs = np.where(dn_avg == 0, np.inf, up_avg / np.where(dn_avg == 0, 1e-12, dn_avg))
    rsi = 100 - 100 / (1 + rs)
    rsi = np.where(dn_avg == 0, 100.0, rsi)
    return rsi


def compute_indicators(df):
    """为 DataFrame 追加策略所需指标列，返回增强后的 df（不修改原对象）。"""
    df = df.copy()
    c = df["Close"].values.astype(float)
    o = df["Open"].values.astype(float)
    h = df["High"].values.astype(float)
    l = df["Low"].values.astype(float)
    v = df["volume"].values.astype(float)
    amt = df["amount"].values.astype(float)

    # 单日涨幅（后复权价）
    df["_pct"] = pd.Series(c).pct_change().values
    # 振幅
    df["_amplitude"] = (h - l) / pd.Series(c).shift(1).values
    # 阳线 / 阴线实体
    df["_is_yang"] = (c > o).astype(int)
    body = np.abs(c - o)
    df["_body_pct"] = body / pd.Series(c).shift(1).values
    # 下影线占比 = 下影线 / 振幅
    lower_shadow = np.minimum(o, c) - l
    rng = h - l
    df["_lower_shadow"] = np.where(rng > 0, lower_shadow / rng, 0.0)

    # 均线
    df["_ma5"] = pd.Series(c).rolling(5).mean().values
    df["_ma20"] = pd.Series(c).rolling(20).mean().values
    df["_ma60"] = pd.Series(c).rolling(60).mean().values

    # BOLL（20 日，2 倍标准差）
    mid = pd.Series(c).rolling(20).mean()
    std = pd.Series(c).rolling(20).std()
    df["_boll_mid"] = mid.values
    df["_boll_up"] = (mid + 2 * std).values
    df["_boll_dn"] = (mid - 2 * std).values
    df["_boll_bw"] = ((mid + 2 * std) - (mid - 2 * std)) / mid.values  # 带宽

    # RSI
    df["_rsi"] = _rsi(c, RSI_N)

    # OBV + 5/10 均线
    direction = np.sign(np.diff(c, prepend=c[0]))
    obv = np.cumsum(direction * v)
    df["_obv"] = obv
    df["_obv_ma5"] = pd.Series(obv).rolling(5).mean().values
    df["_obv_ma10"] = pd.Series(obv).rolling(10).mean().values

    # 20 日涨幅
    df["_gain20"] = (c / pd.Series(c).shift(20).values - 1)

    # 换手率（缺失补 0）
    df["_turn"] = df["turnover_rate"].fillna(0.0).astype(float).values

    # 一字板（买不进）
    df["_yizi"] = df["is_yizi"].fillna(0).astype(bool).values if "is_yizi" in df.columns else np.zeros(len(df), dtype=bool)

    # 量能均线（用于前期基准）
    df["_vol_ma20"] = pd.Series(v).rolling(20).mean().values
    return df


# ─── 第一层：放量拉升段识别 ───────────────────────
def _find_rally_segments(df, idx_end, lookback=RALLY_LOOKBACK):
    """在 [idx_end-lookback+1, idx_end] 内找所有连阳段（Close>Open），按结束日降序返回 (start, end)。"""
    c = df["Close"].values
    o = df["Open"].values
    lo = max(1, idx_end - lookback + 1)  # 至少留一根做 pct 计算
    segs = []
    i = idx_end
    while i >= lo:
        if c[i] > o[i]:
            end = i
            start = i
            while start > 0 and c[start] > o[start]:
                start -= 1
            seg_start = start + 1
            if end - seg_start + 1 >= RALLY_MIN_DAYS:
                segs.append((seg_start, end))
            i = start - 1
        else:
            i -= 1
    return segs


def _check_rally(df, seg_start, seg_end):
    """第一层：拉升段是否满足 6 个条件。"""
    c = df["Close"].values
    o = df["Open"].values
    h = df["High"].values
    v = df["volume"].values
    amt = df["amount"].values
    pct = df["_pct"].values

    # 连阳天数（已保证）
    days = seg_end - seg_start + 1
    if days < RALLY_MIN_DAYS:
        return False

    # 累计涨幅 = (末收 - 段首开) / 段首开
    seg_gain = (c[seg_end] - o[seg_start]) / o[seg_start]
    if seg_gain <= RALLY_MIN_GAIN:
        return False

    # 强势天数：涨幅 >4% 的天数 ≥2
    strong = int(np.sum(pct[seg_start:seg_end + 1] > RALLY_STRONG_PCT))
    if strong < RALLY_STRONG_DAYS:
        return False

    # 最大单日涨幅 >7%
    if np.nanmax(pct[seg_start:seg_end + 1]) <= RALLY_MAX_DAY:
        return False

    # 量能/成交额 对比「前期基准」= 拉升段前 RALLY_BASE_LOOKBACK 日
    base_start = max(0, seg_start - RALLY_BASE_LOOKBACK)
    base_vol = v[base_start:seg_start]
    base_amt = amt[base_start:seg_start]
    if len(base_vol) < 5 or len(base_amt) < 5:
        return False  # 前期数据不足，跳过（新股）
    seg_vol_mean = np.mean(v[seg_start:seg_end + 1])
    base_vol_mean = np.mean(base_vol)
    if seg_vol_mean <= base_vol_mean * RALLY_VOL_RATIO:
        return False
    seg_amt_max = np.max(amt[seg_start:seg_end + 1])
    base_amt_max = np.max(base_amt)
    if seg_amt_max <= base_amt_max * RALLY_AMT_RATIO:
        return False

    return True


def _check_pullback(df, seg_start, seg_end, idx_sig):
    """第二层：缩量回踩段是否满足 5 个条件。回踩段 = [seg_end+1, idx_sig-1]。"""
    c = df["Close"].values
    v = df["volume"].values
    turn = df["_turn"].values

    pb_start = seg_end + 1
    pb_end = idx_sig - 1
    if pb_end - pb_start + 1 < PULLBACK_MIN_DAYS:
        return False

    # 拉升段高点（收盘价口径）
    rally_high = np.max(c[seg_start:seg_end + 1])
    rally_low = c[seg_start]

    # 最大回撤 <35%（回踩段最低收盘 相对 拉升高点）
    pb_low = np.min(c[pb_start:pb_end + 1])
    if (rally_high - pb_low) / rally_high >= PULLBACK_MAX_DD:
        return False

    # 量能萎缩：回踩均量 < 拉升均量 × 0.65
    rally_vol_mean = np.mean(v[seg_start:seg_end + 1])
    pb_vol_mean = np.mean(v[pb_start:pb_end + 1])
    if pb_vol_mean >= rally_vol_mean * PULLBACK_VOL_RATIO:
        return False

    # 量能递减：后半段量 < 前半段 ×0.85
    mid = (pb_start + pb_end) // 2
    first_half = v[pb_start:mid + 1]
    second_half = v[mid + 1:pb_end + 1]
    if len(first_half) == 0 or len(second_half) == 0:
        return False
    if np.mean(second_half) >= np.mean(first_half) * PULLBACK_DECAY:
        return False

    # 价格位置 72%~88%：(T-1 收盘 - 拉升起点) / (拉升高点 - 拉升起点)
    pos = (c[idx_sig - 1] - rally_low) / (rally_high - rally_low) if rally_high > rally_low else 0.0
    if not (PULLBACK_POS_LO <= pos <= PULLBACK_POS_HI):
        return False

    return True


# ─── 第三层：三指标共振 ───────────────────────────
def _check_indicators(df, idx):
    """T-1 日（idx）三指标共振。"""
    c = df["Close"].values

    # BOLL：收盘在下轨~中轨之间，带宽 8%~25%
    bw = df["_boll_bw"].values[idx]
    if np.isnan(bw) or not (BOLL_BAND_LO <= bw <= BOLL_BAND_HI):
        return False
    boll_dn = df["_boll_dn"].values[idx]
    boll_mid = df["_boll_mid"].values[idx]
    if not (boll_dn <= c[idx] <= boll_mid):
        return False

    # OBV：5 日均线在 10 日均线上方，近 3 日递增
    obv_ma5 = df["_obv_ma5"].values[idx]
    obv_ma10 = df["_obv_ma10"].values[idx]
    if np.isnan(obv_ma5) or np.isnan(obv_ma10) or obv_ma5 <= obv_ma10:
        return False
    obv = df["_obv"].values
    if idx - RSI_RISE_DAYS < 0:
        return False
    if not (obv[idx] > obv[idx - 1] > obv[idx - 2]):
        return False

    # RSI：30~55，近 3 日回升
    rsi = df["_rsi"].values[idx]
    if np.isnan(rsi) or not (RSI_LO <= rsi <= RSI_HI):
        return False
    rsi_prev = df["_rsi"].values[idx - RSI_RISE_DAYS]
    if np.isnan(rsi_prev) or rsi <= rsi_prev:
        return False

    return True


# ─── 第四层：K 线形态 ─────────────────────────────
def _check_kline(df, idx):
    """T-1 日 K 线形态。"""
    pct = df["_pct"].values
    amp = df["_amplitude"].values
    lower_shadow = df["_lower_shadow"].values
    is_yang = df["_is_yang"].values
    body_pct = df["_body_pct"].values

    if idx < 2:
        return False
    # 振幅 <6%
    if np.isnan(amp[idx]) or amp[idx] >= KLINE_AMPLITUDE:
        return False
    # 下影线 >25%
    if lower_shadow[idx] <= SHADOW_RATIO:
        return False
    # 不连续大跌：T-2 跌 <5%，T-1 跌 <4%
    if (not np.isnan(pct[idx - 1])) and pct[idx - 1] <= -DROP_T2:
        return False
    if (not np.isnan(pct[idx])) and pct[idx] <= -DROP_T1:
        return False
    # 不三连阴
    if is_yang[idx] == 0 and is_yang[idx - 1] == 0 and is_yang[idx - 2] == 0:
        return False
    # 阴线实体 <3%
    if is_yang[idx] == 0 and (not np.isnan(body_pct[idx])) and body_pct[idx] >= YIN_BODY:
        return False

    return True


# ─── 第五层：支撑与压力 ───────────────────────────
def _check_support(df, seg_start, seg_end, idx_sig):
    """支撑位（回踩段内 ≥2 次触及）与突破前高。"""
    l = df["Low"].values
    c = df["Close"].values
    h = df["High"].values

    pb_start = seg_end + 1
    pb_end = idx_sig - 1
    if pb_end - pb_start + 1 < PULLBACK_MIN_DAYS:
        return False

    # 支撑位：回踩段最低价附近（±2%）被触及 ≥2 次
    pb_low = np.min(l[pb_start:pb_end + 1])
    touches = int(np.sum(l[pb_start:pb_end + 1] <= pb_low * (1 + SUPPORT_TOL)))
    if touches < SUPPORT_TOUCH:
        return False

    # 突破前高 >5%：拉升段高点 > 拉升段前 60 日最高收盘 ×1.05
    base_start = max(0, seg_start - 60)
    if base_start >= seg_start:
        return False
    prior_high = np.max(c[base_start:seg_start])
    rally_high = np.max(h[seg_start:seg_end + 1])
    if rally_high <= prior_high * BREAK_HIGH_RATIO:
        return False

    return True


# ─── 第六层：风险过滤 ─────────────────────────────
def _check_risk(df, seg_start, seg_end, idx_sig):
    """风险过滤（T-1 及回踩期）。"""
    amp = df["_amplitude"].values
    turn = df["_turn"].values
    gain20 = df["_gain20"].values

    idx = idx_sig - 1

    # 单日振幅 >18% 剔除（回踩段内任意一天）
    pb_start = seg_end + 1
    pb_end = idx_sig - 1
    if np.nanmax(amp[pb_start:pb_end + 1]) > MAX_AMPLITUDE:
        return False

    # T-1 换手 1%~10%
    if not (TURN_LO <= turn[idx] <= TURN_HI):
        return False

    # 回踩期均换手 2%~8%
    pb_turn_mean = np.mean(turn[pb_start:pb_end + 1])
    if not (TURN_AVG_LO <= pb_turn_mean <= TURN_AVG_HI):
        return False

    # 20 日涨幅 <50%
    if (not np.isnan(gain20[idx])) and gain20[idx] >= GAIN20_MAX:
        return False

    return True


# ─── 六层漏斗（汇总） ─────────────────────────────
def check_funnel(df, idx_sig):
    """
    判断 idx_sig 日是否通过六层漏斗（漏斗基于 idx_sig-1 及之前数据，无未来函数）。
    返回 (bool, seg) —— seg 为 (拉升段start, 拉升段end)，通过时非空。
    """
    if idx_sig < RALLY_MIN_DAYS + PULLBACK_MIN_DAYS + 2:
        return False, None

    segs = _find_rally_segments(df, idx_sig - 1, RALLY_LOOKBACK)
    for seg_start, seg_end in segs:
        # 第一层 拉升
        if not _check_rally(df, seg_start, seg_end):
            continue
        # 第二层 回踩
        if not _check_pullback(df, seg_start, seg_end, idx_sig):
            continue
        # 第五层 支撑压力（依赖回踩段，放在这里一并判）
        if not _check_support(df, seg_start, seg_end, idx_sig):
            continue
        # 第六层 风险过滤
        if not _check_risk(df, seg_start, seg_end, idx_sig):
            continue
        # 第三层 三指标（T-1）
        if not _check_indicators(df, idx_sig - 1):
            continue
        # 第四层 K 线形态（T-1）
        if not _check_kline(df, idx_sig - 1):
            continue
        return True, (seg_start, seg_end)

    return False, None


# ─── 单只股票逐日回测 ─────────────────────────────
def backtest_stock(code_full, df):
    """对单只股票逐日回测，返回 (已平仓交易, 期末持仓, 信号数)。"""
    code6 = code_full[-6:]
    df = df.sort_values("date").reset_index(drop=True)
    n = len(df)
    if n < MIN_ROWS:
        return code6, [], [], 0

    df = compute_indicators(df)
    c = df["Close"].values.astype(float)
    dates = df["date"].values

    trades = []
    open_lots = []

    holding = False
    cost = 0.0
    buy_date = None
    buy_idx = 0
    peak_high = 0.0          # 持仓期最高价（收盘口径，用于动态止盈/背离）
    peak_vol = 0.0           # 持仓期最大量
    signal_count = 0

    for i in range(n):
        close = c[i]
        date = pd.Timestamp(dates[i])

        # ── 卖出检查（先卖后买，按优先级） ──
        if holding:
            profit = close / cost - 1
            hold_days = i - buy_idx
            v = df["volume"].values[i]
            peak_high = max(peak_high, close)
            peak_vol = max(peak_vol, v)

            reason = None
            # 1. 硬止损 -9%
            if profit <= -HARD_STOP:
                reason = "硬止损-9%"
            # 2. 量价背离
            elif close >= peak_high * DIVERG_PRICE_NEAR and v < peak_vol * DIVERG_VOL_RATIO:
                reason = "量价背离"
            # 3. 动态止盈（从持仓期最高点回撤）
            else:
                profit_peak = peak_high / cost - 1
                if profit_peak > TP_HIGH and close < peak_high * (1 - TP_HIGH_DD):
                    reason = "动态止盈(>15%回撤1%)"
                elif TP_MID <= profit_peak <= TP_HIGH and close < peak_high * (1 - TP_MID_DD):
                    reason = "动态止盈(8~15%回撤1.5%)"
                # 4. 时间止盈
                elif hold_days >= TIME_TP_DAY5 and profit < TIME_TP_GAIN5:
                    reason = "时间止盈(第5日<5%)"
                elif TIME_TP_DAY34[0] <= hold_days <= TIME_TP_DAY34[1] and profit < TIME_TP_GAIN34:
                    reason = "时间止盈(第3~4日<3%)"

            if reason:
                trades.append({
                    "code": code6,
                    "buy_date": pd.Timestamp(buy_date).date(),
                    "buy_price": round(cost, 2),
                    "sell_date": date.date(),
                    "sell_price": round(close, 2),
                    "hold_days": hold_days,
                    "profit_pct": round(profit * 100, 2),
                    "reason": reason,
                })
                holding = False
                peak_high = peak_vol = 0.0

        # ── 买入检查（空仓时） ──
        if not holding:
            passed, seg = check_funnel(df, i)
            if passed:
                # 三重确认之日线部分：突破 BOLL 中轨 或 当日涨幅>2.5%
                boll_mid = df["_boll_mid"].values[i]
                pct = df["_pct"].values[i]
                breakout = (not np.isnan(boll_mid)) and close > boll_mid * BREAK_BOLL
                day_gain = (not np.isnan(pct)) and pct > BUY_DAY_GAIN
                yizi = bool(df["_yizi"].values[i])

                if (breakout or day_gain) and not yizi:
                    cost = close
                    buy_date = date
                    buy_idx = i
                    holding = True
                    peak_high = close
                    peak_vol = df["volume"].values[i]
                    signal_count += 1

    # 期末未平仓
    if holding:
        open_lots.append({
            "code": code6,
            "buy_date": pd.Timestamp(buy_date).date(),
            "buy_price": round(cost, 2),
            "hold_days": n - 1 - buy_idx,
            "last_price": round(c[-1], 2),
            "floating_pct": round((c[-1] / cost - 1) * 100, 2),
        })

    return code6, trades, open_lots, signal_count


# ─── 并行 + 导出 ─────────────────────────────────
def _worker(args):
    code_full, df = args
    try:
        return backtest_stock(code_full, df)
    except Exception as e:
        return code_full[-6:], [], [], f"{e}"


def _task_iter(full_df):
    for code, g in full_df.groupby("code"):
        if len(g) >= MIN_ROWS:
            yield code, g.sort_values("date").reset_index(drop=True)


def _export_excel(all_trades, all_open, out_path):
    trades_df = pd.DataFrame(all_trades)
    open_df = pd.DataFrame(all_open)

    # 按股汇总
    summary_rows = []
    if not trades_df.empty:
        for code, g in trades_df.groupby("code"):
            n_trades = len(g)
            wins = int((g["profit_pct"] > 0).sum())
            losses = int((g["profit_pct"] < 0).sum())
            summary_rows.append({
                "code": code,
                "交易笔数": n_trades,
                "盈利笔数": wins,
                "亏损笔数": losses,
                "胜率%": round(wins / n_trades * 100, 1),
                "平均盈亏%": round(g["profit_pct"].mean(), 2),
                "累计盈亏%": round(g["profit_pct"].sum(), 2),
                "平均持仓天数": round(g["hold_days"].mean(), 1),
            })
    summary_df = pd.DataFrame(summary_rows).sort_values("累计盈亏%", ascending=False)

    config_df = pd.DataFrame([
        ["开始日期", START_DATE], ["结束日期", END_DATE],
        ["数据", "后复权 stock_daily_houfuquan_enhanced_v2.pkl"],
        ["第一层-放量拉升", f"连阳≥{RALLY_MIN_DAYS} 涨幅>{RALLY_MIN_GAIN:.0%} 量>{RALLY_VOL_RATIO}倍 强势≥{RALLY_STRONG_DAYS}天 单日>{RALLY_MAX_DAY:.0%}"],
        ["第二层-缩量回踩", f"≥{PULLBACK_MIN_DAYS}天 回撤<{PULLBACK_MAX_DD:.0%} 量<{PULLBACK_VOL_RATIO:.0%} 位置{PULLBACK_POS_LO:.0%}~{PULLBACK_POS_HI:.0%}"],
        ["第三层-三指标", f"BOLL带宽{BOLL_BAND_LO:.0%}~{BOLL_BAND_HI:.0%} RSI{RSI_LO:.0f}~{RSI_HI:.0f} OBV金叉+3日增"],
        ["第四层-K线", f"振幅<{KLINE_AMPLITUDE:.0%} 下影>{SHADOW_RATIO:.0%} 不三连阴"],
        ["第五层-支撑压力", f"支撑触及≥{SUPPORT_TOUCH}次 突破前高>{BREAK_HIGH_RATIO:.0%}"],
        ["第六层-风险", f"振幅<{MAX_AMPLITUDE:.0%} 换手{TURN_LO:.0f}~{TURN_HI:.0f}% 20日涨幅<{GAIN20_MAX:.0%}"],
        ["买入", f"突破BOLL中轨×{BREAK_BOLL} 或 涨幅>{BUY_DAY_GAIN:.1%}"],
        ["卖出", f"止损-{HARD_STOP:.0%} 量价背离 动态止盈 时间止盈"],
        ["仓位", "份额制(每只独立回测，无组合约束)"],
        ["说明", "分钟级确认(30m/60m MACD/分钟量/分时急跌)未实现，留待后续"],
    ], columns=["参数", "值"])

    with pd.ExcelWriter(out_path, engine="openpyxl") as w:
        trades_df.to_excel(w, sheet_name="交易明细", index=False)
        summary_df.to_excel(w, sheet_name="按股汇总", index=False)
        if not open_df.empty:
            open_df.to_excel(w, sheet_name="期末持仓", index=False)
        config_df.to_excel(w, sheet_name="策略配置", index=False)

    return len(trades_df), len(summary_df), len(open_df)


def main():
    t0 = time.time()
    print(f"[{datetime.now().strftime('%H:%M:%S')}] 加载 pkl: {PKL_PATH}", flush=True)
    full_df = pd.read_pickle(PKL_PATH)
    full_df["date"] = pd.to_datetime(full_df["date"])
    full_df = full_df[(full_df["date"] >= START_DATE) & (full_df["date"] <= END_DATE)]
    n_codes = full_df["code"].nunique()
    print(f"[{datetime.now().strftime('%H:%M:%S')}] 过滤后: {len(full_df):,} 行 / {n_codes} 只 / "
          f"{full_df['date'].min().date()} ~ {full_df['date'].max().date()}", flush=True)

    all_trades, all_open, errors = [], [], []
    total_signals = 0
    done = 0

    print(f"[{datetime.now().strftime('%H:%M:%S')}] 并行回测({N_WORKERS} 进程)...", flush=True)
    with ProcessPoolExecutor(max_workers=N_WORKERS) as executor:
        for code6, trades, open_lots, sig in executor.map(_worker, _task_iter(full_df), chunksize=8):
            done += 1
            if isinstance(sig, str):  # 错误信息
                errors.append((code6, sig))
                continue
            all_trades.extend(trades)
            all_open.extend(open_lots)
            total_signals += sig
            if done % 500 == 0:
                print(f"  已处理 {done}/{n_codes}, 交易 {len(all_trades):,} 笔, "
                      f"耗时 {(time.time()-t0)/60:.1f}min", flush=True)

    print(f"[{datetime.now().strftime('%H:%M:%S')}] 回测完成: {done} 只, 错误 {len(errors)} 只, "
          f"买入信号 {total_signals:,} 次, 已平仓交易 {len(all_trades):,} 笔, 期末持仓 {len(all_open):,} 批", flush=True)
    if errors:
        print(f"  错误样本: {errors[:5]}", flush=True)

    print(f"[{datetime.now().strftime('%H:%M:%S')}] 导出 Excel...", flush=True)
    n_t, n_s, n_o = _export_excel(all_trades, all_open, OUT_PATH)
    print(f"  完成: {OUT_PATH}", flush=True)
    print(f"  交易明细 {n_t:,} 行 / 按股汇总 {n_s:,} 只 / 期末持仓 {n_o:,} 行", flush=True)

    # 终端汇总
    if all_trades:
        t = pd.DataFrame(all_trades)
        wins = (t["profit_pct"] > 0).sum()
        print(f"\n===== 全量汇总 =====")
        print(f"  总交易 {len(t):,} 笔, 盈利 {wins:,} 笔, 胜率 {wins/len(t)*100:.1f}%")
        print(f"  平均盈亏 {t['profit_pct'].mean():.2f}%, 中位数 {t['profit_pct'].median():.2f}%")
        print(f"  累计盈亏 {t['profit_pct'].sum():.2f}%, 平均持仓 {t['hold_days'].mean():.1f} 天")
        print(f"  盈亏分布: >+10% {int((t['profit_pct']>10).sum()):,} / +3~10% {int(((t['profit_pct']>3)&(t['profit_pct']<=10)).sum()):,} "
              f"/ -3~+3% {int(((t['profit_pct']>=-3)&(t['profit_pct']<=3)).sum()):,} / -10~-3% {int(((t['profit_pct']>=-10)&(t['profit_pct']<-3)).sum()):,} "
              f"/ <-10% {int((t['profit_pct']<-10).sum()):,}")

    print(f"\n总耗时 {(time.time()-t0)/60:.1f} min")


if __name__ == "__main__":
    main()

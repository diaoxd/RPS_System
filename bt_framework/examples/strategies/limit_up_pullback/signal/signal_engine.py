# -*- coding: utf-8 -*-
"""
阶段2 - 分钟信号层

信号体系（已确认 2026-09-16）：
  主买入（级别优先：60分钟 > 15分钟 > 日线）：
    60分钟：7.1 MACD金叉 / 7.1.1 MA20>MA60持续+MA5上穿MA20 / 7.2 RSI进43-57+SKDJ金叉 / 7.3 MA5金叉MA10(三档)
    15分钟：7.4 EXP1(12)金叉EXP2(50) / 7.2(15分钟级别)
    日线  ：站上5日线 + 量>MA(vol,5)（独立信号）
  做T（不建仓，单独标记）：
    5分钟：7.5 MA5金叉MA20 / 7.2(5分钟级别)

窗口：涨停日后 11 个交易日。
预热：分钟指标（60分钟MA60等）需历史数据，切片时往前多取 20 个交易日做预热，
      但信号只在 11 天窗口内判定。

输出：信号表 pickle（code/limit_date/gene/tier/信号/信号时间/级别）

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/signal/signal_engine.py [limit]
"""
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
import MyTT

BASE = r"c:\tool\RPS市场分析系统\bt_framework"
# 脚本在子目录运行时，确保项目根目录入 sys.path，便于 find_anchor_box 内 import bt_framework
if os.path.dirname(BASE) not in sys.path:
    sys.path.insert(0, os.path.dirname(BASE))
CAND = os.path.join(BASE, r"examples\strategies\limit_up_pullback\select\candidates.pkl")
MIN5 = os.path.join(BASE, r"data\minute_5.pkl")
MIN15 = os.path.join(BASE, r"data\minute_15.pkl")
MIN60 = os.path.join(BASE, r"data\minute_60_qfq.pkl")
DAILY = os.path.join(BASE, r"data\stock_daily_enhanced.pkl")
OUT = os.path.join(BASE, r"examples\strategies\limit_up_pullback\signal\signals.pkl")

# ── 可调参数 ──
SIGNAL_VERSION = "V9"     # "V9"=涨停结构回调突破0.382买入; "V8"=SKDJ金叉K<50; "V7"=原7.1~7.7分钟金叉（默认关闭）
SKDJ_K_MAX = 50           # V9/V8: SKDJ金叉时K值上限（低位金叉）
BOX_BAND_LO = 0.20       # V9: 金叉日(开+收)/2 落在 [箱体下沿 - 20%×振幅, 箱体下沿 + 30%×振幅] 非对称区间内
BOX_BAND_HI = 0.30
RSI_N = 6                # RSI 周期（默认6，短线）
RSI_LO, RSI_HI = 43, 57  # 7.2 的 RSI 阈值区间
MACD_PARAM = (12, 26, 9)
SKDJ_PARAM = (9, 3)
EXP_PARAM = (12, 50)
WARMUP_DAYS = 20         # 分钟指标预热：往前多读的交易日数（60分钟MA60需60根≈15天）
WIN_DAYS = 15            # 回调窗口：涨停后交易日数
COND_DAYS = 10           # 路径B条件单有效期：跌破0.192后追踪盘中突破的交易日数
MIN_START = pd.Timestamp("2020-01-01")  # 分钟数据起点（前复权60分钟 2020 起）
ANCHOR_MAX = 0.30          # 锚点涨幅上限：涨停日收盘价/前11日最低点-1 ≤ 此值；None=不过滤
MA20_MARGIN = 0.01         # 7.3.2 交叉价距 MA20 下限：pos ≤ MA20×(1-margin)，剔除贴边追高；0=不筛


# ── 指标 ──
def skdj(close, high, low, n=9, m=3):
    """慢速随机 SKDJ（通达信标准）：raw→RSV=EMA(raw,M)→K=EMA(RSV,M)→D=MA(K,M)。返回 (K, D)"""
    close = np.asarray(close, dtype=float)
    high = np.asarray(high, dtype=float)
    low = np.asarray(low, dtype=float)
    lowv = MyTT.LLV(low, n)
    highv = MyTT.HHV(high, n)
    rng = highv - lowv
    raw = np.where(rng == 0, 50.0, (close - lowv) / np.where(rng == 0, 1, rng) * 100)
    rsv = MyTT.EMA(raw, m)   # RSV 先做 EMA 平滑（通达信标准，此前漏掉）
    k = MyTT.EMA(rsv, m)
    d = MyTT.MA(k, m)
    return k, d


def golden_cross(s1, s2):
    """s1 上穿 s2 → bool 数组（首元素 False）"""
    return MyTT.CROSS(np.asarray(s1), np.asarray(s2))


def first_dt(dt_arr, cond):
    """条件为 True 的第一根 K 线的 dt；无则 None"""
    idx = np.flatnonzero(cond)
    if len(idx) == 0:
        return None
    return dt_arr[idx[0]]


def _slice(mdf, warmup_start, win_start, win_end):
    """切片 [warmup_start, win_end 15:00]，返回 (sub, valid)。
    valid=True 的行属于 11 天信号窗口；其余为预热行（只参与指标计算）。"""
    lo = pd.Timestamp(warmup_start)
    hi = pd.Timestamp(win_end) + pd.Timedelta(hours=15)
    sub = mdf[(mdf["dt"] >= lo) & (mdf["dt"] <= hi)].reset_index(drop=True)
    valid = (sub["dt"] >= pd.Timestamp(win_start)).values
    return sub, valid


def detect_60min(sub, valid):
    """60分钟信号：7.1 / 7.1.1 / 7.2 / 7.3，返回 [(信号名, dt), ...]（独立检测，不互抢）"""
    if len(sub) < 60:
        return []
    c = sub["close"].values.astype(float)
    h = sub["high"].values.astype(float)
    l = sub["low"].values.astype(float)
    dt = sub["dt"].values

    dif, dea, _ = MyTT.MACD(c, *MACD_PARAM)
    ma20 = MyTT.MA(c, 20)
    ma60 = MyTT.MA(c, 60)

    # 7.1 MACD金叉 + 前置：MA20>MA60 且 MA60 连续向上（当前>前一个>前两个）
    ma60_up = np.zeros_like(c, dtype=bool)
    ma60_up[2:] = (ma60[2:] > ma60[1:-1]) & (ma60[1:-1] > ma60[:-2])
    c71 = golden_cross(dif, dea) & (ma20 > ma60) & ma60_up & valid

    r = MyTT.RSI(c, RSI_N)
    k, d = skdj(c, h, l, *SKDJ_PARAM)
    r_in = np.zeros_like(c, dtype=bool)
    r_in[1:] = (r[:-1] < RSI_LO) & (r[1:] >= RSI_LO) & (r[1:] <= RSI_HI)
    c72 = r_in & golden_cross(k, d) & (dif <= dea) & valid

    ma5 = MyTT.MA(c, 5)
    ma10 = MyTT.MA(c, 10)

    # 7.1.1 MA20>MA60 连续4根中≥3根成立 + MA5上穿MA20
    above = ma20 > ma60
    cnt = np.zeros(len(c), dtype=int)
    for k in range(4):
        sh = np.zeros(len(c), dtype=bool)
        if k == 0:
            sh = above
        else:
            sh[k:] = above[:-k]
        cnt += sh.astype(int)
    c711 = (cnt >= 3) & golden_cross(ma5, ma20) & valid

    # 金叉判断 ma5/ma10 四舍五入到分，避免浮点误差导致的「真的大那么零点几分」的假金叉
    cross = golden_cross(np.round(ma5, 2), np.round(ma10, 2))
    bull = ma20 > ma60
    # 金叉交叉点价格：MA5/MA10 两线在相邻两根K线间线性插值求交点（替代「金叉K线收盘价」近似），
    # 交叉价再与 MA20/MA60 比较判定三档，避免大阳线金叉时收盘价冲上 MA20 导致的误判。
    ma5_prev = np.roll(ma5, 1); ma5_prev[0] = ma5[0]
    ma10_prev = np.roll(ma10, 1); ma10_prev[0] = ma10[0]
    denom = (ma5 - ma5_prev) - (ma10 - ma10_prev)
    lam = np.where(np.abs(denom) > 1e-12, (ma10_prev - ma5_prev) / denom, 0.0)
    pos = np.where(cross, ma5_prev + lam * (ma5 - ma5_prev), c)
    c731 = cross & bull & (pos < ma60) & valid
    c732 = cross & bull & (pos >= ma60) & (pos <= ma20 * (1 - MA20_MARGIN)) & valid
    c733 = cross & bull & (pos > ma20) & valid

    results = []
    for name, cond in [("7.1", c71), ("7.1.1", c711), ("7.2", c72), ("7.3.1", c731), ("7.3.2", c732), ("7.3.3", c733)]:
        idx = np.flatnonzero(cond)
        if len(idx) == 0:
            continue
        i = idx[0]
        if name in ("7.3.1", "7.3.2", "7.3.3"):
            # 附带交叉点价格与当根 MA20，便于后续做「距MA20下限」等分层筛选
            results.append((name, dt[i], float(pos[i]), float(ma20[i])))
        else:
            results.append((name, dt[i], None, None))
    return results


def detect_15min(sub, valid):
    """15分钟信号：7.4（EXP金叉/穿越）/ 7.2，返回 (信号名, dt) 或 None"""
    if len(sub) < 50:
        return None
    c = sub["close"].values.astype(float)
    h = sub["high"].values.astype(float)
    l = sub["low"].values.astype(float)
    o = sub["open"].values.astype(float)
    dt = sub["dt"].values

    exp1, exp2 = MyTT.EXPMA(c, *EXP_PARAM)
    cross = golden_cross(exp1, exp2)
    prev_close = np.roll(c, 1)
    prev_close[0] = c[0]
    cross_a = (prev_close < exp1) & (prev_close < exp2) & (c > exp1) & (c > exp2)
    cross_b = (o < exp1) & (o < exp2) & (c > exp1) & (c > exp2)
    c74 = (cross | cross_a | cross_b) & valid

    r = MyTT.RSI(c, RSI_N)
    k, d = skdj(c, h, l, *SKDJ_PARAM)
    dif, dea, _ = MyTT.MACD(c, *MACD_PARAM)
    r_in = np.zeros_like(c, dtype=bool)
    r_in[1:] = (r[:-1] < RSI_LO) & (r[1:] >= RSI_LO) & (r[1:] <= RSI_HI)
    c72 = r_in & golden_cross(k, d) & (dif <= dea) & valid

    for name, cond in [("7.4", c74), ("7.2", c72)]:
        t = first_dt(dt, cond)
        if t is not None:
            return name, t
    return None


def detect_5min(sub, valid):
    """5分钟做T信号：7.5 MA5金叉MA20 / 7.2，返回 (信号名, dt) 或 None"""
    if len(sub) < 20:
        return None
    c = sub["close"].values.astype(float)
    h = sub["high"].values.astype(float)
    l = sub["low"].values.astype(float)
    dt = sub["dt"].values

    ma5 = MyTT.MA(c, 5)
    ma20 = MyTT.MA(c, 20)
    c75 = golden_cross(ma5, ma20) & valid

    r = MyTT.RSI(c, RSI_N)
    k, d = skdj(c, h, l, *SKDJ_PARAM)
    dif, dea, _ = MyTT.MACD(c, *MACD_PARAM)
    r_in = np.zeros_like(c, dtype=bool)
    r_in[1:] = (r[:-1] < RSI_LO) & (r[1:] >= RSI_LO) & (r[1:] <= RSI_HI)
    c72 = r_in & golden_cross(k, d) & (dif <= dea) & valid

    for name, cond in [("7.5", c75), ("7.2", c72)]:
        t = first_dt(dt, cond)
        if t is not None:
            return name, t
    return None


def detect_daily(win):
    """日线信号：站上5日线 + 量>MA(vol,5)，返回 (信号名, date) 或 None"""
    c = win["Close"].values.astype(float)
    ma5 = win["ma5"].values.astype(float)
    vol = win["volume"].values.astype(float)
    vol_ma5 = win["vol_ma5"].values.astype(float)
    dates = win["date"].values
    cond = (c > ma5) & (vol > vol_ma5)
    idx = np.flatnonzero(cond)
    if len(idx) == 0:
        return None
    return "日线", dates[idx[0]]


def detect_skdj_daily(dd, idx, code):
    """V9: 涨停后11天内，日线SKDJ K上穿D 且 金叉时K<SKDJ_K_MAX。
    前置（杜绝弱势股）：①金叉日收盘 ≥ 锚点箱体下沿（不在涨炸模型下沿之下）；②金叉日收盘 ≥ MA20。
    返回 (信号名, date) 或 None。"""
    end = min(idx + 1 + WIN_DAYS, len(dd))
    if idx + 1 >= end:
        return None
    box = find_anchor_box(dd, idx, code)
    if box is None:
        return None
    bottom, _ = box
    c = dd["Close"].values.astype(float)
    h = dd["High"].values.astype(float)
    l = dd["Low"].values.astype(float)
    ma20 = MyTT.MA(c, 20)
    k, d = skdj(c, h, l, *SKDJ_PARAM)
    cross = golden_cross(k, d)
    k_low = k < SKDJ_K_MAX
    for i in range(idx + 1, end):
        if not (cross[i] and k_low[i]):
            continue
        ci = c[i]
        m20 = ma20[i]
        if ci < bottom:            # ① 不在涨炸模型下沿之下
            continue
        if np.isnan(m20) or ci < m20:   # ② 不在 MA20 之下
            continue
        return "SKDJ金叉", dd["date"].iloc[i]
    return None


def find_anchor_box(dd, idx, code):
    """V9: 找涨停锚点（断板日）所在的箱体，返回 (bottom_price, top_price) 或 None。

    反向箱体 = 锚点左侧最近的孤立涨停（find_bottom）起的涨停结构。
    先 find_bottom(search_end_idx=idx+1) 定位该结构底部索引，再在 find_models
    结果里取 bottom_idx 相等的那个箱体的修正后上下沿价格（find_models 的 top
    经 find_max_high_top 修正为区间内涨停K线最高价，可能 < 锚点，故不能用
    bottom_idx<=idx<=top_idx 直接匹配）。
    """
    from bt_framework.examples.limit_up_box import find_bottom, find_models
    high = dd["High"].values.astype(float)
    close = dd["Close"].values.astype(float)
    low = dd["Low"].values.astype(float)
    code6 = code[-6:] if isinstance(code, str) and len(code) >= 6 else None
    bottom_idx = find_bottom(high, close, low, idx + 1, code6)
    if bottom_idx == -1:
        return None
    models = find_models(high, close, low, search_end_idx=idx + 1, code=code6)
    for m in models:
        if m["bottom_idx"] == bottom_idx:
            return m["bottom_price"], m["top_price"]
    return None


def detect_skdj_box_daily(dd, idx, code):
    """V9: 涨停后11天内，SKDJ金叉 且 K<SKDJ_K_MAX 且 金叉日(开盘+收盘)/2 落在
    [箱体下沿 - 20%×振幅, 箱体下沿 + 30%×振幅] 非对称区间内。返回 (信号名, date) 或 None。"""
    box = find_anchor_box(dd, idx, code)
    if box is None:
        return None
    bottom, top = box
    amp = top - bottom
    lo_band = bottom - amp * BOX_BAND_LO
    hi_band = bottom + amp * BOX_BAND_HI

    end = min(idx + 1 + WIN_DAYS, len(dd))
    if idx + 1 >= end:
        return None
    c = dd["Close"].values.astype(float)
    o = dd["Open"].values.astype(float)
    h = dd["High"].values.astype(float)
    l = dd["Low"].values.astype(float)
    k, d = skdj(c, h, l, *SKDJ_PARAM)
    cross = golden_cross(k, d)
    k_low = k < SKDJ_K_MAX
    for i in range(idx + 1, end):
        mid = (o[i] + c[i]) / 2
        if cross[i] and k_low[i] and lo_band <= mid <= hi_band:
            return "SKDJ金叉", dd["date"].iloc[i]
    return None


def classify_board(code):
    """代码 → main(主板10%) / reg(注册制>10%放宽)"""
    if code.startswith("SH"):
        return "reg" if code[2:].startswith("688") else "main"
    if code.startswith("SZ"):
        return "reg" if code[2:].startswith(("300", "301")) else "main"
    return "reg"  # BJ 北证


def _is_limit_row(dd, i, code):
    """某日是否涨停（选股层口径：主板≥9.8%；注册制>10%且上影<3%）"""
    if i <= 0:
        return False
    prev_close = float(dd["Close"].iloc[i - 1])
    if prev_close <= 0:
        return False
    close = float(dd["Close"].iloc[i])
    pct = close / prev_close - 1
    if classify_board(code) == "main":
        return pct >= 0.098
    upper_shadow = (float(dd["High"].iloc[i]) - close) / close
    return pct > 0.10 and upper_shadow < 0.03


def _is_limit_or_zhaban(dd, i, code):
    """某日是否涨停或炸板：盘中最高价触及涨停价（炸板=触及但收盘未封住）。
    struct 结构识别用此口径，把炸板日也纳入涨停结构（如 000058 2022-05-26 收盘9.7%未封、盘中触板）。"""
    if i <= 0:
        return False
    prev_close = float(dd["Close"].iloc[i - 1])
    if prev_close <= 0:
        return False
    high_pct = float(dd["High"].iloc[i]) / prev_close - 1
    if classify_board(code) == "main":
        return high_pct >= 0.098
    return high_pct > 0.10


def _is_one_word_limit(dd, i, code):
    """买入日开盘即一字涨停：开盘价==最高价 且 涨停（开盘封死，买不进）"""
    if float(dd["Open"].iloc[i]) != float(dd["High"].iloc[i]):
        return False
    return _is_limit_row(dd, i, code)


def _is_one_word_limit_down(dd, i, code):
    """买入日开盘即一字跌停：开盘价==最低价 且 跌停（开盘封死跌停，防御性过滤）"""
    if float(dd["Open"].iloc[i]) != float(dd["Low"].iloc[i]):
        return False
    if i <= 0:
        return False
    prev_close = float(dd["Close"].iloc[i - 1])
    if prev_close <= 0:
        return False
    pct = float(dd["Close"].iloc[i]) / prev_close - 1
    if classify_board(code) == "main":
        return pct <= -0.098
    return pct < -0.10


def detect_box_breakout_daily(dd, idx, code):
    """新V9买入路径B（条件单版）：回调收盘跌破 0.192 位置(r192) → 挂条件单@r192，
    未来 COND_DAYS 个交易日内盘中突破成交，只成交一次。

    结构 = 锚点(idx) + 前5个交易日内涨停/炸板，合计 ≤ 2（防追高）。
    箱体上沿 = 结构涨停收盘价高点；下沿 = min(影子开盘价低点, 当天最低价)。
    成交价：跳空高开(Open>r192)→开盘价 Open；否则盘中 High≥r192 → r192。
    一字涨停突破日（开盘即封板买不进）→ 整体作废（不顺延）。

    返回 (信号名, 成交日, 成交价, 是否跌破下沿) 或 None。
    """
    # ① 结构涨停集合：锚点 + 前5个交易日内涨停/炸板
    struct = [idx]
    for j in range(max(0, idx - 5), idx):
        if _is_limit_or_zhaban(dd, j, code):
            struct.append(j)
    if len(struct) > 2:
        return None  # 合计 > 2，防追高

    # ② 箱体上下沿：上沿=结构涨停收盘价高点；下沿=min(影子开盘价低点, 当天最低价)
    tops = [float(dd["Close"].iloc[j]) for j in struct]
    bottoms = []
    for j in struct:
        prev_close = float(dd["Close"].iloc[j - 1]) if j > 0 else float(dd["Open"].iloc[j])
        bottoms.append(min(float(dd["Open"].iloc[j]), prev_close, float(dd["Low"].iloc[j])))
    top = max(tops)
    bottom = min(bottoms)
    amp = top - bottom
    if amp <= 0:
        return None
    r192 = bottom + 0.192 * amp

    # ③ 条件单：回调窗口内首次收盘跌破 r192 → 挂单，未来 COND_DAYS 日盘中突破成交
    end = min(idx + 1 + WIN_DAYS, len(dd))
    for i in range(idx + 1, end):
        if float(dd["Close"].iloc[i]) >= r192:
            continue  # 尚未跌破 0.192，继续等回调
        # 跌破 0.192 → 挂条件单 @ r192，未来 COND_DAYS 个交易日追踪盘中突破
        broke_bottom = float(dd["Close"].iloc[i]) < bottom  # 挂单日是否已跌破下沿
        for j in range(i + 1, min(i + 1 + COND_DAYS, end)):
            if float(dd["Close"].iloc[j]) < bottom:
                broke_bottom = True  # 挂单期间收盘跌破下沿
            if _is_one_word_limit(dd, j, code):
                return None  # 一字涨停突破日买不进 → 整体作废（不顺延）
            op = float(dd["Open"].iloc[j])
            hi = float(dd["High"].iloc[j])
            if op > r192:          # 跳空高开越过挂单价 → 开盘价成交
                return "破0.192条件单", dd["date"].iloc[j], op, broke_bottom
            if hi >= r192:         # 盘中触及挂单价 → r192 成交
                return "破0.192条件单", dd["date"].iloc[j], r192, broke_bottom
        return None  # COND_DAYS 日未突破 → 作废
    return None


# ── 主流程 ──
def main(limit=None):
    print("加载候选 + 日线 ...", flush=True)
    cand = pd.read_pickle(CAND)
    daily = pd.read_pickle(DAILY)

    # 脏票过滤：分钟数据与日线复权口径不一致的票，跳过（登记在 data/bad_minute_codes.txt）
    BAD_PATH = os.path.join(BASE, r"data\bad_minute_codes.txt")
    BAD_CODES = set()
    if os.path.exists(BAD_PATH):
        with open(BAD_PATH, encoding="utf-8") as f:
            BAD_CODES = {ln.strip() for ln in f if ln.strip()}
    if BAD_CODES:
        n1 = len(cand)
        hit = int(cand["code"].isin(BAD_CODES).sum())
        cand = cand[~cand["code"].isin(BAD_CODES)].reset_index(drop=True)
        print(f"  [过滤] 脏票登记 {len(BAD_CODES)} 只，命中候选 {hit} 只 → 候选 {n1} → {len(cand)}", flush=True)

    n0 = len(cand)
    cand = cand[cand["limit_date"] >= MIN_START].reset_index(drop=True)
    print(f"  候选 {n0} → 过滤涨停日<{MIN_START.date()} 后 {len(cand)}", flush=True)

    if limit:
        cand = cand.head(limit).reset_index(drop=True)
        print(f"  [调试] 仅处理前 {limit} 个", flush=True)

    daily["vol_ma5"] = daily.groupby("code")["volume"].transform(lambda s: s.rolling(5).mean())
    daily_map = {c: g for c, g in daily.groupby("code")}
    del daily

    if SIGNAL_VERSION in ("V8", "V9"):
        min60 = {}   # V8/V9 用日线SKDJ，不加载分钟数据
        min15 = {}
        min5 = {}
    else:
        print("加载分钟数据（60）...", flush=True)
        min60 = pd.read_pickle(MIN60)
        min15 = {}   # 15分钟无 2020-2026 覆盖，跳过
        min5 = {}    # 5分钟无 2020-2026 覆盖，跳过

    t0 = time.time()
    records = cand.to_dict("records")

    def process_one(r):
        rows = []
        code = r["code"]
        limit_date = r["limit_date"]
        dd = daily_map.get(code)
        if dd is None:
            return rows
        dd = dd.reset_index(drop=True)
        pos = dd.index[dd["date"] == limit_date].tolist()
        if not pos:
            return rows
        idx = pos[0]
        if idx + 1 >= len(dd):
            return rows
        # ── V9: 仅路径B「0.192条件单」（SKDJ金叉路径已废弃）
        if SIGNAL_VERSION == "V9":
            box_hit = detect_box_breakout_daily(dd, idx, code)
            if box_hit:
                sig_name, sig_date, buy_price, break_bottom = box_hit
                rows.append({
                    "code": code, "limit_date": limit_date, "gene": r["gene"], "tier": r["tier"],
                    "limit_count": r.get("limit_count"), "zhaban_count": r.get("zhaban_count"),
                    "signal": sig_name, "signal_time": sig_date, "level": "日线",
                    "buy_price": buy_price, "break_bottom": break_bottom,
                })
            return rows
        # ── V8: 日线SKDJ金叉（兼容保留） ──
        if SIGNAL_VERSION == "V8":
            hit = detect_skdj_daily(dd, idx, code)
            if hit:
                sig_name, sig_date = hit
                rows.append({
                    "code": code, "limit_date": limit_date, "gene": r["gene"], "tier": r["tier"],
                    "limit_count": r.get("limit_count"), "zhaban_count": r.get("zhaban_count"),
                    "signal": sig_name, "signal_time": sig_date, "level": "日线",
                })
            return rows
        # ── V7: 原7.1~7.7分钟金叉（默认关闭，保留对比） ──
        # 锚点涨幅过滤：只保留 ≤ ANCHOR_MAX 的候选（涨停日收盘价/前11日最低点-1）
        if ANCHOR_MAX is not None and idx >= 1:
            lo11 = dd.iloc[max(0, idx - 11):idx]["Low"].min()
            if lo11 > 0 and dd["Close"].iloc[idx] / lo11 - 1 > ANCHOR_MAX:
                return rows
        # 窗口：涨停后 11 个交易日；预热：往前 20 个交易日
        win = dd.iloc[idx + 1: idx + 1 + WIN_DAYS]
        if len(win) == 0:
            return rows
        win_start = win["date"].iloc[0]
        win_end = win["date"].iloc[-1]
        warmup_start = dd["date"].iloc[max(0, idx - WARMUP_DAYS)]

        sig = None
        # ① 60分钟（独立检测：7.1/7.1.1/7.2/7.3 不互抢）
        if code in min60:
            sub, valid = _slice(min60[code], warmup_start, win_start, win_end)
            if len(sub):
                hits = detect_60min(sub, valid)
                if hits:
                    sig = True  # 标记 60分钟已命中，跳过 15分钟/日线
                    for name, t, cp, m20 in hits:
                        rows.append({
                            "code": code, "limit_date": limit_date, "gene": r["gene"], "tier": r["tier"],
                            "signal": name, "signal_time": t, "level": "60分钟",
                            "cross_price": cp, "ma20_at_cross": m20,
                        })
        # ② 15分钟
        if sig is None and code in min15:
            sub, valid = _slice(min15[code], warmup_start, win_start, win_end)
            if len(sub):
                hit = detect_15min(sub, valid)
                if hit:
                    sig = (*hit, "15分钟")
        # ③ 日线
        if sig is None:
            hit = detect_daily(win)
            if hit:
                sig = (*hit, "日线")

        if isinstance(sig, tuple):
            rows.append({
                "code": code, "limit_date": limit_date, "gene": r["gene"], "tier": r["tier"],
                "signal": sig[0], "signal_time": sig[1], "level": sig[2],
            })

        # ④ 5分钟做T信号（单独，不参与主买入判定）
        if code in min5:
            sub, valid = _slice(min5[code], warmup_start, win_start, win_end)
            if len(sub):
                t_hit = detect_5min(sub, valid)
                if t_hit is not None:
                    rows.append({
                        "code": code, "limit_date": limit_date, "gene": r["gene"], "tier": r["tier"],
                        "signal": t_hit[0], "signal_time": t_hit[1], "level": "5分钟(做T)",
                    })
        return rows

    rows = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        for i, sub_rows in enumerate(ex.map(process_one, records)):
            rows.extend(sub_rows)
            if (i + 1) % 500 == 0:
                print(f"  进度 {i+1}/{len(records)}，命中 {len(rows)}，耗时 {time.time()-t0:.0f}s", flush=True)

    sig_df = pd.DataFrame(rows)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    sig_df.to_pickle(OUT)
    print(f"\n完成：处理 {len(cand)} 候选，命中 {len(sig_df)} 条信号，耗时 {time.time()-t0:.0f}s")
    if len(sig_df):
        print("  主买入信号分布:")
        print(sig_df[sig_df["level"] != "5分钟(做T)"].groupby(["level", "signal"]).size().to_string())
    print(f"  已保存 → {OUT}")


if __name__ == "__main__":
    import sys
    lim = int(sys.argv[1]) if len(sys.argv) > 1 else None
    main(limit=lim)

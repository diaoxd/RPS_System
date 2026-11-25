# -*- coding: utf-8 -*-
"""
阶段1 - 日线选股层

规则（已与用户确认 2026-09-15）：
  1.1 涨停：主板(600/601/603/605/000/001/002/003) 涨幅≥9.8%；
           创业/科创/北证(300/301/688/920/83/87/88) 涨幅>10% 且 (High-Close)/Close<3%
  1.2 基因：涨停日前 11 个交易日内 0~2 个涨停（0=孤立涨停可进，2=double，其余=single）
  1.3 回调三档：涨停后 11 天内取最深回落（V9改：可破箱体下沿，但最低值≥下沿-30%×箱体振幅）
        收盘破箱体下沿 → 深；盘中破下沿 → 中；未破 → 浅；跌破下沿-30%振幅 → 剔除
  1.4 缩量：回调期最小量 < 涨停日/断板日天量的一半
  1.5 量价：回调期内出现「放量上涨日」(pct>0 且 volume>MA(vol,5)&MA(vol,60))
            且其前一天 MA10、MA20 双升

输出：候选表 pickle（code/涨停日/基因/档位/回调区间/放量上涨日），供阶段2分钟信号层用

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/select/select_stocks.py
"""
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed

import pandas as pd

DAILY = r"c:\tool\RPS市场分析系统\bt_framework\data\stock_daily_enhanced.pkl"
# 脚本在子目录运行时，确保项目根目录入 sys.path，便于 detect_pullback 内 import bt_framework
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(DAILY)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
OUT = r"c:\tool\RPS市场分析系统\bt_framework\examples\strategies\limit_up_pullback\select\candidates.pkl"

# ── 可调参数 ──
CHASE_HIGH_PCT = 0.35  # 追高阈值（可配置）：前11天(含当前日)Low最低→当前涨停收盘，涨幅>此值剔除
# 60分钟前复权数据 2020 起；vol_ma60 需 60 交易日预热
# → 选股起点 2020-01-01，预热起点往前补约3个月
MIN_LIMIT_DATE = pd.Timestamp("2020-01-01")
DATA_START = pd.Timestamp("2019-08-01")      # 数据预热起点：往前补约3个月做 vol_ma60(60交易日)预热


def classify_board(code):
    """代码 → main(主板10%) / reg(注册制>10%放宽)"""
    if code.startswith("SH"):
        return "reg" if code[2:].startswith("688") else "main"
    if code.startswith("SZ"):
        return "reg" if code[2:].startswith(("300", "301")) else "main"
    return "reg"  # BJ 北证


def add_indicators(df, board):
    """加派生列：涨幅、涨停标记、成交量均线、MA10/20昨日值"""
    d = df.sort_values("date").reset_index(drop=True).copy()
    d["prev_close"] = d["Close"].shift(1)
    d["pct_chg"] = d["Close"] / d["prev_close"] - 1
    d["high_chg"] = d["High"] / d["prev_close"] - 1
    if board == "main":
        d["is_limit"] = d["pct_chg"] >= 0.098
        d["is_zhaban"] = (d["high_chg"] >= 0.098) & (d["pct_chg"] < 0.098)
    else:
        upper_shadow = (d["High"] - d["Close"]) / d["Close"]
        d["is_limit"] = (d["pct_chg"] > 0.10) & (upper_shadow < 0.03)
        d["is_zhaban"] = (d["high_chg"] > 0.10) & (d["pct_chg"] <= 0.10)
    d["vol_ma5"] = d["volume"].rolling(5).mean()
    d["vol_ma60"] = d["volume"].rolling(60).mean()
    d["ma10_prev"] = d["ma10"].shift(1)
    d["ma20_prev"] = d["ma20"].shift(1)
    return d


def detect_gene(d, idx):
    """涨停基因：前11天内 0≤涨停数≤2 且 涨停数+炸板数≤3（允许孤立涨停，涨停可连可不连）。
    返回 (gene, limit_count, zhaban_count) 或 None（limit_count/zhaban_count 供后续分组统计）。"""
    start = max(0, idx - 11)
    win = d.iloc[start:idx]
    limit_count = int(win["is_limit"].sum())
    zhaban_count = int(win["is_zhaban"].sum())
    if not (0 <= limit_count <= 2):
        return None
    if limit_count + zhaban_count > 3:
        return None
    gene = "double" if limit_count == 2 else "single"
    return gene, limit_count, zhaban_count


def _anchor_box(d, idx, code):
    """锚点所在反向箱体 → (bottom_price, top_price) 或 None（与 signal_engine.find_anchor_box 一致）"""
    from bt_framework.examples.limit_up_box import find_bottom, find_models
    high = d["High"].values.astype(float)
    close = d["Close"].values.astype(float)
    low = d["Low"].values.astype(float)
    code6 = code[-6:] if isinstance(code, str) and len(code) >= 6 else None
    bottom_idx = find_bottom(high, close, low, idx + 1, code6)
    if bottom_idx == -1:
        return None
    for m in find_models(high, close, low, search_end_idx=idx + 1, code=code6):
        if m["bottom_idx"] == bottom_idx:
            return m["bottom_price"], m["top_price"]
    return None


def detect_pullback(d, idx, code):
    """1.3 回调约束（V9改）：涨停后11天内可破箱体下沿，但最低值不得低于 下沿-30%×箱体振幅。
    三档：deep=收盘破箱体下沿 / mid=盘中破箱体下沿 / shallow=未破；跌破 floor 返回 None。"""
    box = _anchor_box(d, idx, code)
    if box is None:
        return None
    bottom, top = box
    floor = bottom - 0.30 * (top - bottom)
    pb = d.iloc[idx + 1: idx + 12]
    if len(pb) == 0:
        return None
    tier = "shallow"
    for _, r in pb.iterrows():
        if r["Low"] < floor:
            return None  # 跌破箱体下沿-30%振幅，剔除
        if r["Close"] < bottom:
            tier = "deep"
        elif r["Low"] < bottom and tier == "shallow":
            tier = "mid"
    return tier


def check_shrink(d, idx, gene):
    """1.4 缩量：回调期最小量 < 天量一半。天量=涨停日+后一天成交量最大"""
    pb = d.iloc[idx + 1: idx + 12]
    if len(pb) == 0:
        return False
    next_vol = d["volume"].iloc[idx + 1] if idx + 1 < len(d) else 0
    max_vol = max(d["volume"].iloc[idx], next_vol)  # 涨停日/断板日天量
    return pb["volume"].min() < max_vol * 0.5


def check_ma20_up(d, idx):
    """锚点日收盘价 > MA20 且 MA20 向上（ma20 > 前一日 ma20）。MA20 向下的锚点不考虑。"""
    close = d["Close"].iloc[idx]
    ma20 = d["ma20"].iloc[idx]
    ma20_prev = d["ma20_prev"].iloc[idx]
    if pd.isna(ma20) or pd.isna(ma20_prev):
        return False
    return close > ma20 and ma20 > ma20_prev


def check_chase_high(d, idx):
    """追高硬剔除：前11天（含当前涨停日）Low最低 → 当前涨停日收盘价，
    涨幅 > CHASE_HIGH_PCT 返回 True（>阈值剔除，防追高）。"""
    lo11 = d.iloc[max(0, idx - 11): idx + 1]["Low"].min()
    close = d["Close"].iloc[idx]
    return close / lo11 - 1 > CHASE_HIGH_PCT


def check_week_ma5(d, idx):
    """涨停日收盘价必须高于动态周线MA5（week_ma5，每日漂移，非周五闭环）"""
    close = d["Close"].iloc[idx]
    wma5 = d["week_ma5"].iloc[idx]
    if pd.isna(wma5):
        return False
    return close > wma5


def check_vol_price(d, idx):
    """1.5 量价前置过滤：找放量上涨日且其前一天MA10/20双升。返回上涨日date或None"""
    pb = d.iloc[idx + 1: idx + 12]
    for j in range(len(pb)):
        up_pos = idx + 1 + j  # 在d中的位置
        r = d.iloc[up_pos]
        if r["pct_chg"] > 0 and r["volume"] > r["vol_ma5"] and r["volume"] > r["vol_ma60"]:
            # 前一天 MA10/20 双升
            if up_pos - 1 >= 0:
                prev = d.iloc[up_pos - 1]
                if prev["ma10"] > prev["ma10_prev"] and prev["ma20"] > prev["ma20_prev"]:
                    return r["date"]
    return None


def process_stock(code, df):
    """处理单只股票 → 候选 dict 列表（涨停日+基因+档位+缩量；买点由阶段2分钟金叉确定）"""
    board = classify_board(code)
    d = add_indicators(df, board)
    out = []
    limit_pos = d.index[d["is_limit"]].tolist()
    for idx in limit_pos:
        # ① 标识涨停判断：下一天也涨停（连板中）→ 跳过，只用断板日
        if idx + 1 < len(d) and d["is_limit"].iloc[idx + 1]:
            continue
        res = detect_gene(d, idx)
        if res is None:
            continue
        gene, limit_count, zhaban_count = res
        if check_chase_high(d, idx):    # 追高硬剔除（涨幅 > CHASE_HIGH_PCT）
            continue
        if not check_week_ma5(d, idx):  # 涨停日收盘 > 动态周线MA5
            continue
        if not check_ma20_up(d, idx):   # 锚点 close>MA20 且 MA20 向上（向下不考虑）
            continue
        tier = detect_pullback(d, idx, code)
        if tier is None:
            continue
        if not check_shrink(d, idx, gene):
            continue
        out.append({
            "code": code,
            "limit_date": d["date"].iloc[idx],
            "gene": gene,
            "tier": tier,
            "chase_high": False,  # 已硬剔除，恒False（兼容下游 ma2060 脚本）
            "limit_count": limit_count,      # 锚点前11天涨停数
            "zhaban_count": zhaban_count,    # 锚点前11天炸板数
        })
    return out


def main():
    print("加载日线 ...")
    daily = pd.read_pickle(DAILY)
    # 预热起点往前补约3个月（vol_ma60 需60交易日）
    daily = daily[daily["date"] >= DATA_START]
    # 剔除前复权 min(Close)<0.5 的股票（负价/失真，不参与回测）
    code_min = daily.groupby("code")["Close"].min()
    bad = set(code_min[code_min < 0.5].index)
    if bad:
        daily = daily[~daily["code"].isin(bad)]
    print(f"剔除前复权<0.5股票 {len(bad)} 只")
    groups = [(c, g) for c, g in daily.groupby("code")]
    print(f"共 {len(groups)} 只，开始选股 ...")

    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(process_stock, c, g): c for c, g in groups}
        for fut in as_completed(futs):
            try:
                results.extend(fut.result())
            except Exception as e:
                print(f"[异常] {futs[fut]}: {e}", flush=True)

    cand = pd.DataFrame(results)
    if len(cand):
        cand = cand[cand["limit_date"] >= MIN_LIMIT_DATE]  # 只保留分钟数据起点之后的候选
        cand = cand.sort_values(["limit_date", "code"]).reset_index(drop=True)
    cand.to_pickle(OUT)
    print(f"\n完成：候选 {len(cand)} 条，耗时 {time.time()-t0:.0f}s")
    if len(cand):
        print(f"  基因分布: {cand['gene'].value_counts().to_dict()}")
        print(f"  档位分布: {cand['tier'].value_counts().to_dict()}")
        print(f"  覆盖股票: {cand['code'].nunique()} 只")
        print(f"  涨停日范围: {cand['limit_date'].min()} ~ {cand['limit_date'].max()}")
    print(f"  已保存 → {OUT}")


if __name__ == "__main__":
    main()

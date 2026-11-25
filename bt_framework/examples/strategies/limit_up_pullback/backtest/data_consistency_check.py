# -*- coding: utf-8 -*-
"""
分钟60级数据 vs 日线数据 一致性判断（取收盘时间）

口径：
  分钟收盘 = 每票每天最后一根60分钟K线（15:00）的 close
  日线收盘 = stock_daily_enhanced.pkl 当日 Close
  比值 ratio = 分钟收盘 / 日线收盘，正常应长期 ≈ 1
  断层判定：存在 |ratio - 1| > 2% 的天，或 ratio 相对前一交易日突变 >20%

输出：
  ① 汇总：总票数 / 完全一致 / 不一致票数
  ② 不一致票清单（按最大偏差降序）：最大偏差、偏差日期、断层后比值
  ③ 按断层日期聚合（看是否是系统性同日断层）

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/backtest/data_consistency_check.py
"""
import os
import sys
import numpy as np
import pandas as pd

BASE = r"c:\tool\RPS市场分析系统\bt_framework"
MIN60 = os.path.join(BASE, r"data\minute_60.pkl")
DAILY = os.path.join(BASE, r"data\stock_daily_enhanced.pkl")

TOL = 0.02          # 单日比值偏离 1 超过 2% 视为不一致
JUMP = 0.20         # 比值相对前一日突变超过 20% 视为断层


def main():
    min60 = pd.read_pickle(MIN60)
    daily = pd.read_pickle(DAILY)
    daily_map = {c: g.reset_index(drop=True) for c, g in daily.groupby("code")}

    # 每票每天的分钟收盘（15:00 最后一根 close），日期 → close
    def min_close_map(df):
        df = df[df["dt"].notna()]
        d = df["dt"].dt.normalize()
        g = df.groupby(d)["close"].last()
        return g

    bad = []   # (code, 匹配天数, 不一致天数, 最大偏差%, 最大偏差日期, 断层后比值, 断层前比值, 断层日期)
    consistent = 0
    no_daily = 0
    total = 0

    for code, mdf in min60.items():
        total += 1
        dd = daily_map.get(code)
        if dd is None:
            no_daily += 1
            continue
        mc = min_close_map(mdf)
        dmap = pd.Series(dd["Close"].values, index=pd.to_datetime(dd["date"]))
        # 对齐：分钟日期 ∩ 日线日期
        common = mc.index.intersection(dmap.index)
        if len(common) == 0:
            continue
        ratio = mc.loc[common] / dmap.loc[common]
        ratio = ratio[np.isfinite(ratio) & (ratio > 0)]
        if len(ratio) == 0:
            continue
        dev = (ratio - 1).abs()
        n_bad = int((dev > TOL).sum())
        if n_bad == 0:
            consistent += 1
            continue
        # 找最大偏差
        imax = dev.idxmax()
        max_dev = dev.loc[imax] * 100
        max_ratio = ratio.loc[imax]
        # 断层日期：比值相对前一日突变（且比值本身偏离1）→ 取最早一次
        r = ratio.sort_index()
        prev = r.shift(1)
        jump_mask = ((r / prev - 1).abs() > JUMP) & (dev.sort_index() > TOL)
        jump_dates = r.index[jump_mask]
        if len(jump_dates) == 0:
            jump_date = imax
        else:
            jump_date = jump_dates[0]
        # 断层前后比值
        pre = ratio[ratio.index < jump_date]
        post = ratio[ratio.index >= jump_date]
        pre_r = pre.median() if len(pre) else np.nan
        post_r = post.median() if len(post) else np.nan
        bad.append((code, len(common), n_bad, max_dev, imax, max_ratio, pre_r, post_r, jump_date))

    print("=" * 78)
    print("分钟60 vs 日线 收盘一致性判断")
    print("=" * 78)
    print(f"分钟数据票数 {total}，日线缺 {no_daily}，完全一致 {consistent}，不一致 {len(bad)}")

    if not bad:
        print("全部一致，无断层。")
        return

    # 按最大偏差降序
    bad.sort(key=lambda x: -x[3])

    # 导出不一致票清单（登记在案，供 signal_engine / 下载脚本复用）
    out_path = os.path.join(BASE, r"data\bad_minute_codes.txt")
    with open(out_path, "w", encoding="utf-8") as f:
        for code, *_ in bad:
            f.write(code + "\n")
    print(f"\n已登记 {len(bad)} 只脏票 → {out_path}")

    print(f"\n{'代码':<11s}{'匹配天':>5s}{'异常天':>5s}{'最大偏差':>9s}{'异常日':>12s}{'分钟/日线':>10s}{'断层前比值':>10s}{'断层后比值':>10s}{'断层日':>12s}")
    for code, n, nb, md, dt, mr, pre, post, jd in bad:
        def fmt(v):
            return f"{v:.3f}" if np.isfinite(v) else "  —"
        print(f"{code:<11s}{n:>5d}{nb:>5d}{md:>8.1f}%{str(dt.date()):>12s}{mr:>10.4f}{fmt(pre):>10s}{fmt(post):>10s}{str(jd.date()):>12s}")

    # 按断层日期聚合
    print(f"\n=== 按断层日期聚合（看是否系统性同日断层）===")
    jd_series = pd.Series([str(jd.date()) for *_, jd in bad])
    agg = jd_series.value_counts().head(20)
    for d, cnt in agg.items():
        codes = [c for c, *_, jd in bad if str(jd.date()) == d]
        print(f"  {d}: {cnt} 只  {codes[:12]}{'...' if len(codes)>12 else ''}")


if __name__ == "__main__":
    main()

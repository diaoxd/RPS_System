# -*- coding: utf-8 -*-
"""
分析买入价与MA60的偏离度对获利概率的影响。

偏离度 = (买入价 - MA60) / MA60 × 100%

分段统计：
  < 10%   (贴近MA60买入)
  10%-20%
  20%-30%
  30%-40%
  > 40%   (远高于MA60追高买入)

用法：
    cd c:/tool/RPS市场分析系统
    python bt_framework/examples/analyze_ma60_distance.py <Excel路径> [策略名过滤]
    python bt_framework/examples/analyze_ma60_distance.py   # 自动找最新Excel
"""

import os
import sys
import glob

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _PROJECT_ROOT)

import numpy as np
import pandas as pd
from MyTT import MA

from bt_framework.data_loader import load_all_stock_data


def _read_trade_excel(excel_path):
    """读取回测Excel，自动适配 header=0 / header=1 两种格式"""
    for h in [0, 1]:
        df = pd.read_excel(excel_path, sheet_name="交易明细", header=h)
        if "代码" in df.columns and "买入日期" in df.columns and "买入价" in df.columns:
            return df
    raise ValueError(f"无法识别的Excel格式，列名: {list(df.columns)}")


def analyze(excel_path, strategy_filter=None):
    """读取回测Excel，计算MA60偏离度与胜率的关系"""
    df = _read_trade_excel(excel_path)
    if df.empty:
        print("无交易数据")
        return

    # 按策略名过滤
    if strategy_filter:
        df = df[df["策略"].astype(str).str.contains(strategy_filter)]
        if df.empty:
            print(f"未找到匹配策略 '{strategy_filter}' 的交易")
            return
        print(f"筛选策略: {strategy_filter}")

    print(f"读取交易记录: {len(df)} 笔")
    print(f"涉及股票: {df['代码'].nunique()} 只\n")

    # 提取唯一股票代码（补零到6位，Excel可能吃掉前导零）
    codes = sorted(df["代码"].astype(str).str.strip().str.zfill(6).unique())

    # 加载股票数据
    tdx_dir = r"C:\tool\Tdx MPV V1.24++\T0002\export\1day"
    print(f"加载 {len(codes)} 只股票日线数据...")
    stock_data = load_all_stock_data(codes, tdx_dir, verbose=False, n_jobs=10)

    # 为每笔交易计算 MA60 偏离度
    rows = []
    skipped = 0
    for _, trade in df.iterrows():
        code = str(trade["代码"]).strip().zfill(6)
        buy_date_str = str(trade["买入日期"]).strip()
        buy_price = float(trade["买入价"])
        pnl = float(trade["盈亏金额"])
        ret_pct = float(trade["收益率%"])

        sdf = stock_data.get(code)
        if sdf is None or sdf.empty:
            skipped += 1
            continue

        try:
            buy_date = pd.Timestamp(buy_date_str)
            if buy_date not in sdf.index:
                skipped += 1
                continue

            idx_loc = sdf.index.get_loc(buy_date)
            if idx_loc < 60:
                skipped += 1
                continue

            close_arr = sdf["Close"].values
            ma60_arr = MA(close_arr, 60)
            ma60_val = ma60_arr[idx_loc]

            if np.isnan(ma60_val) or ma60_val <= 0:
                skipped += 1
                continue

            ratio = (buy_price - ma60_val) / ma60_val * 100
            rows.append({
                "代码": code,
                "策略": str(trade.get("策略", "")),
                "买入日期": trade["买入日期"],
                "买入价": buy_price,
                "MA60": round(ma60_val, 2),
                "偏离度%": round(ratio, 2),
                "收益率%": ret_pct,
                "盈亏金额": pnl,
                "盈利": 1 if pnl > 0 else 0,
            })
        except Exception:
            skipped += 1

    if not rows:
        print("没有成功匹配到MA60数据")
        return

    result_df = pd.DataFrame(rows)
    print(f"成功匹配: {len(result_df)} 笔 (跳过 {skipped} 笔)\n")

    # 分段统计
    buckets = [
        ("  < 10%  (贴近MA60)",   -999,  10),
        ("10%-20% (温和偏离)",      10,  20),
        ("20%-30% (明显偏离)",      20,  30),
        ("30%-40% (大幅偏离)",      30,  40),
        ("  > 40%  (追高买入)",      40, 999),
    ]

    print(f"{'=' * 80}")
    print(f"  MA60偏离度 与 获利概率 关联分析")
    print(f"{'=' * 80}")
    print(f"  {'偏离区间':<25} {'笔数':>5} {'盈利笔':>5} {'胜率':>7} {'平均盈亏':>10} {'平均收益':>8} {'总盈亏':>12}")
    print(f"  {'─' * 75}")

    for label, lo, hi in buckets:
        subset = result_df[(result_df["偏离度%"] >= lo) & (result_df["偏离度%"] < hi)]
        n = len(subset)
        if n == 0:
            print(f"  {label:<25} {'—':>5}")
            continue
        wins = subset["盈利"].sum()
        wr = wins / n * 100
        avg_pnl = subset["盈亏金额"].mean()
        avg_ret = subset["收益率%"].mean()
        total_pnl = subset["盈亏金额"].sum()

        bar = "█" * int(wr / 5)
        print(f"  {label:<25} {n:>5} {wins:>5} {wr:>6.1f}% {bar} {avg_pnl:>+9.0f}元 {avg_ret:>+7.2f}% {total_pnl:>+11.0f}元")

    # 整体
    total_n = len(result_df)
    total_wins = result_df["盈利"].sum()
    print(f"  {'─' * 75}")
    print(f"  {'合计':<25} {total_n:>5} {total_wins:>5} {total_wins/total_n*100:>6.1f}% {result_df['盈亏金额'].mean():>+9.0f}元 {result_df['收益率%'].mean():>+7.2f}% {result_df['盈亏金额'].sum():>+11.0f}元")

    # 偏离度 vs 收益率 分布特征
    print(f"\n{'=' * 80}")
    print(f"  偏离度 vs 收益率 分布特征")
    print(f"{'=' * 80}")
    corr = result_df["偏离度%"].corr(result_df["收益率%"])
    print(f"  相关系数: {corr:.3f}  (负值=偏离越大收益越低)")

    for pct in [10, 25, 50, 75, 90]:
        q = np.percentile(result_df["偏离度%"], pct)
        subset = result_df[result_df["偏离度%"] <= q]
        wr = subset["盈利"].sum() / len(subset) * 100 if len(subset) > 0 else 0
        print(f"  偏离度 ≤ {q:.1f}% (P{pct}): {len(subset)}笔, 胜率{wr:.1f}%")


if __name__ == "__main__":
    reports_dir = os.path.join(_PROJECT_ROOT, "reports")
    if len(sys.argv) > 1:
        path = sys.argv[1]
        strategy_filter = sys.argv[2] if len(sys.argv) > 2 else None
    else:
        # 自动找最新的回测Excel（优先MA5交叉，其次策略4，再次策略3）
        for prefix in ["回测交易记录_ma5_cross_ma20", "回测交易记录_策略4", "回测交易记录_策略3", "回测交易记录_"]:
            files = sorted(glob.glob(os.path.join(reports_dir, f"{prefix}*.xlsx")), reverse=True)
            if files:
                path = files[0]
                break
        else:
            print("未找到回测Excel，请指定路径")
            print("用法: python bt_framework/examples/analyze_ma60_distance.py <Excel路径> [策略名过滤]")
            sys.exit(1)
        strategy_filter = None
        print(f"自动选择: {os.path.basename(path)}\n")

    analyze(path, strategy_filter)

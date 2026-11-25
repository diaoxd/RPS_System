# -*- coding: utf-8 -*-
"""
阶段0 - 分钟数据探查脚本（只读，不写任何文件）

用途：确认分钟数据的时间范围、时间桶规则、前复权一致性，
     为 5/15/30/60 分钟聚合方案提供依据。

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/data_prep/explore_data.py
"""
import os
import pandas as pd

BASE = r"C:\tool\Tdx MPV V1.24++\T0002\export"
MIN1_DIR = os.path.join(BASE, "1minute")
MIN5_DIR = os.path.join(BASE, "5minute")

# 样本股票：深主板、沪主板、创业板、北证各一只
SAMPLES = ["SZ#000001.txt", "SH#600519.txt", "SZ#300750.txt", "BJ#920000.txt"]


def read_minute_file(path, period):
    """读通达信分钟TXT（GBK，TAB分隔），跳过说明行+表头行。"""
    rows = []
    with open(path, "r", encoding="gbk", errors="ignore") as f:
        lines = f.readlines()
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "日期" in line or "时间" in line and "开盘" in line:
            continue
        parts = line.split("\t")
        if len(parts) < 8:
            continue
        rows.append(parts)
    if not rows:
        return None
    if period == "1min":
        cols = ["date", "time", "open", "high", "low", "close", "volume", "amount"]
    else:
        cols = ["date", "time", "open", "high", "low", "close", "volume", "amount"]
    df = pd.DataFrame(rows, columns=cols)
    for c in ["open", "high", "low", "close", "volume", "amount"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def main():
    print("=" * 70)
    print("探查1：目录文件数与前缀分布")
    print("=" * 70)
    for d in [MIN1_DIR, MIN5_DIR]:
        if os.path.isdir(d):
            files = os.listdir(d)
            print(f"{os.path.basename(d)}: {len(files)} 个文件")

    print()
    print("=" * 70)
    print("探查2：各样本股票的时间范围与每天分钟数")
    print("=" * 70)
    for fname in SAMPLES:
        p1 = os.path.join(MIN1_DIR, fname)
        if not os.path.exists(p1):
            print(f"  [1min] {fname}: 不存在")
            continue
        df1 = read_minute_file(p1, "1min")
        if df1 is None or df1.empty:
            print(f"  [1min] {fname}: 空")
            continue
        # 日期范围
        dmin, dmax = df1["date"].min(), df1["date"].max()
        # 抽样看一天的分钟数
        first_day = df1["date"].iloc[0]
        one_day = df1[df1["date"] == first_day]
        print(f"  [1min] {fname}: {dmin} ~ {dmax} | 首日({first_day})根数={len(one_day)}")
        print(f"         首日时间序列: {list(one_day['time'].head(8))} ... {list(one_day['time'].tail(3))}")

        # 5分钟对比
        p5 = os.path.join(MIN5_DIR, fname)
        if os.path.exists(p5):
            df5 = read_minute_file(p5, "5min")
            if df5 is not None and not df5.empty:
                print(f"  [5min] {fname}: {df5['date'].min()} ~ {df5['date'].max()} | 首日根数={len(df5[df5['date']==first_day])}")
        print()

    print("=" * 70)
    print("探查3：1分钟 vs 5分钟 前复权价格一致性（SZ000001）")
    print("=" * 70)
    fname = "SZ#000001.txt"
    df1 = read_minute_file(os.path.join(MIN1_DIR, fname), "1min")
    df5 = read_minute_file(os.path.join(MIN5_DIR, fname), "5min")
    if df1 is not None and df5 is not None:
        d0 = df1["date"].iloc[0]
        d1 = df1[df1["date"] == d0]
        d5 = df5[df5["date"] == d0]
        print(f"  日期 {d0}")
        print(f"  [1min] 首根: O={d1['open'].iloc[0]} H={d1['high'].iloc[0]} L={d1['low'].iloc[0]} C={d1['close'].iloc[0]}")
        print(f"  [5min] 首根: O={d5['open'].iloc[0]} H={d5['high'].iloc[0]} L={d5['low'].iloc[0]} C={d5['close'].iloc[0]}")
        # 对比前5分钟聚合（1分钟前5根聚合） vs 5分钟首根
        first5 = d1.head(5)
        agg_open = first5["open"].iloc[0]
        agg_high = first5["high"].max()
        agg_low = first5["low"].min()
        agg_close = first5["close"].iloc[-1]
        print(f"  [聚合] 1分钟前5根聚合成5分钟: O={agg_open} H={agg_high} L={agg_low} C={agg_close}")
        print(f"  → 若 [5min]首根 与 [聚合] 一致，说明时间桶规则=按结束时间每5分钟一组")

    print()
    print("=" * 70)
    print("探查4：分钟数据 vs 项目增强日线 前复权一致性")
    print("=" * 70)
    try:
        proj = os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", "data", "stock_daily_enhanced.pkl")
        proj = os.path.abspath(proj)
        daily = pd.read_pickle(proj)
        code = "SZ000001"
        sub = daily[daily["code"] == code].sort_values("date")
        # 找分钟数据首日对应的日线
        if df1 is not None:
            d0 = df1["date"].iloc[0].replace("/", "-")
            row = sub[sub["date"].astype(str) == d0]
            if not row.empty:
                print(f"  日期 {d0}: 日线 Close={row['Close'].iloc[0]}, 分钟当日末根收盘={df1[df1['date']==d0]['close'].iloc[-1]}")
            else:
                print(f"  {code} 日线里找不到 {d0}（可能日期格式差异），跳过")
        print(f"  增强日线字段: {list(daily.columns)}")
    except Exception as e:
        print(f"  读增强日线失败: {e}")


if __name__ == "__main__":
    main()

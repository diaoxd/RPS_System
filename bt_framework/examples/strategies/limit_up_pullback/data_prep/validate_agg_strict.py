# -*- coding: utf-8 -*-
"""
严格验证 - 100只全交易日、三周期、逐根交叉对比（独立实现）

与 aggregate_minute.py 的 aggregate()（groupby+cumcount）不同，
这里用「逐日循环 + iloc 切片」独立实现聚合，两套算法结果一致才算真正确。
同时统计每天5分钟根数分布，检查「每天固定48根」的序号分组假设是否成立。

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/data_prep/validate_agg_strict.py
"""
import os
import sys
import random

import pandas as pd
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from aggregate_minute import read_min5

MIN5 = r"C:\tool\Tdx MPV V1.24++\T0002\export\5minute"
DATA = r"c:\tool\RPS市场分析系统\bt_framework\data"


def independent_agg(df5, k):
    """独立聚合：逐日循环 + 每k根切片（与 aggregate() 交叉验证）"""
    rows = []
    for day, grp in df5.groupby("date", sort=False):
        g = grp.reset_index(drop=True)
        for i in range(0, len(g), k):
            chunk = g.iloc[i:i + k]
            rows.append({
                "date": day,
                "time": chunk["time"].iloc[-1],
                "open": chunk["open"].iloc[0],
                "high": chunk["high"].max(),
                "low": chunk["low"].min(),
                "close": chunk["close"].iloc[-1],
                "volume": chunk["volume"].sum(),
                "amount": chunk["amount"].sum(),
            })
    return pd.DataFrame(rows)


def main():
    random.seed(7)
    print("加载聚合 pkl ...")
    aggs = {
        15: pd.read_pickle(os.path.join(DATA, "minute_15.pkl")),
        30: pd.read_pickle(os.path.join(DATA, "minute_30.pkl")),
        60: pd.read_pickle(os.path.join(DATA, "minute_60.pkl")),
    }
    codes = random.sample(list(aggs[15].keys()), 100)
    print(f"抽 {len(codes)} 只，全交易日逐根交叉验证\n")

    # 1. 根数分布（每天5分钟根数）
    day_cnts = []
    for code in codes:
        df5 = read_min5(os.path.join(MIN5, code[:2] + "#" + code[2:] + ".txt"))
        day_cnts.extend(df5.groupby("date").size().tolist())
    day_cnts = pd.Series(day_cnts)
    print("== 每天5分钟根数分布 ==")
    print(day_cnts.value_counts().sort_index().to_string())
    print(f"  共 {len(day_cnts)} 个交易日，其中 48 根占 {int((day_cnts == 48).mean() * 100)}%\n")

    # 2. 逐根交叉验证
    fail = 0
    total_roots = 0
    for code in codes:
        df5 = read_min5(os.path.join(MIN5, code[:2] + "#" + code[2:] + ".txt"))
        for period, k in [(15, 3), (30, 6), (60, 12)]:
            indep = independent_agg(df5, k)
            pkl = aggs[period][code].copy()
            pkl["time"] = pkl["dt"].dt.strftime("%H%M")
            merged = pkl.merge(indep, on=["date", "time"], suffixes=("_p", "_i"))
            total_roots += len(merged)
            if len(merged) != len(pkl) or len(merged) != len(indep):
                fail += 1
                print(f"  ❌ {code} {period}分钟 行数不一致 pkl={len(pkl)} indep={len(indep)} merge={len(merged)}")
                continue
            ohlc_ok = all(
                np.allclose(merged[c + "_p"], merged[c + "_i"], atol=0.01)
                for c in ["open", "high", "low", "close"])
            amt_ok = np.allclose(merged["amount_p"], merged["amount_i"], atol=1.0)
            vol_ok = (merged["volume_p"].astype("int64") == merged["volume_i"].astype("int64")).all()
            if not (ohlc_ok and amt_ok and vol_ok):
                fail += 1
                print(f"  ❌ {code} {period}分钟 数值不一致")
    print(f"== 交叉验证：共对比 {total_roots} 根，失败 {fail} 组 ==")
    print("✅ 全部一致" if fail == 0 else f"❌ 有 {fail} 处不一致")


if __name__ == "__main__":
    main()

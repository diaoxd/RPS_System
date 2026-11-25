# -*- coding: utf-8 -*-
"""
阶段0 验证 - 随机抽测5只，核对 5分钟源数据 vs 15/30/60 聚合结果

验证点：
  1. 每天根数：5分钟=48、15分钟=16、30分钟=8、60分钟=4
  2. 15分钟第1根 = 5分钟前3根聚合（open首/high max/low min/close末/volume sum）
  3. 午休断点处理：60分钟时间戳应为 10:30 / 11:30 / 14:00 / 15:00

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/data_prep/validate_agg.py
"""
import os
import sys
import random

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from aggregate_minute import read_min5

MIN5 = r"C:\tool\Tdx MPV V1.24++\T0002\export\5minute"
DATA = r"c:\tool\RPS市场分析系统\bt_framework\data"


def main():
    print("加载聚合结果（3个 pkl）...")
    agg15 = pd.read_pickle(os.path.join(DATA, "minute_15.pkl"))
    agg30 = pd.read_pickle(os.path.join(DATA, "minute_30.pkl"))
    agg60 = pd.read_pickle(os.path.join(DATA, "minute_60.pkl"))

    random.seed(42)
    codes = random.sample(list(agg15.keys()), 5)
    print(f"随机抽测 5 只：{codes}\n")

    for code in codes:
        f = os.path.join(MIN5, code[:2] + "#" + code[2:] + ".txt")
        df5 = read_min5(f)
        d15, d30, d60 = agg15[code], agg30[code], agg60[code]

        # 取一个有完整交易的交易日（根数=48的那天）
        cnt = df5.groupby("date").size()
        full_days = cnt[cnt == 48].index
        day = full_days[0]

        m5 = df5[df5["date"] == day]
        m15 = d15[d15["date"] == day]
        m30 = d30[d30["date"] == day]
        m60 = d60[d60["date"] == day]

        print("=" * 72)
        print(f"{code}  交易日 {day}")
        print(f"  根数: 5分钟={len(m5)}  15分钟={len(m15)}  30分钟={len(m30)}  60分钟={len(m60)}")

        # 验证15分钟第1根 = 5分钟前3根聚合
        f3 = m5.head(3)
        agg_o = f3["open"].iloc[0]
        agg_h = f3["high"].max()
        agg_l = f3["low"].min()
        agg_c = f3["close"].iloc[2]
        agg_v = f3["volume"].sum()
        r15 = m15.iloc[0]
        ok = (abs(agg_o - r15["open"]) < 0.01 and abs(agg_h - r15["high"]) < 0.01
              and abs(agg_l - r15["low"]) < 0.01 and abs(agg_c - r15["close"]) < 0.01
              and agg_v == r15["volume"])
        print(f"  [15分钟第1根校验] {'✅ 一致' if ok else '❌ 不一致'}")
        print(f"      5分钟前3根聚合: O={agg_o} H={agg_h} L={agg_l} C={agg_c} V={agg_v}")
        print(f"      15分钟第1根:     O={r15['open']} H={r15['high']} L={r15['low']} C={r15['close']} V={r15['volume']}")

        # 时间戳（验证午休断点）
        print(f"  60分钟时间戳: {[t.strftime('%H:%M') for t in m60['dt']]}")
        print(f"  30分钟时间戳: {[t.strftime('%H:%M') for t in m30['dt']]}")
        print(f"  15分钟时间戳: {[t.strftime('%H:%M') for t in m15['dt']]}")


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""
单股调试：MA5金叉MA20 + MA60斜率向上 策略信号逐日打印。

用法：
    cd c:/tool/RPS市场分析系统
    python bt_framework/examples/debug_ma5_cross_ma20_single.py 600519          # 指定代码
    python bt_framework/examples/debug_ma5_cross_ma20_single.py 600519 above   # 指定场景
    python bt_framework/examples/debug_ma5_cross_ma20_single.py                # 默认 002456 above
"""

import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _PROJECT_ROOT)

import numpy as np
import pandas as pd
from MyTT import MA

from bt_framework.tdx_funcs import REF, CROSS, HHV, HHVBARS, IF
from bt_framework.data_loader import load_stock, resolve_file_path
from bt_framework.examples.strategies.moving_stop_profit import compute_moving_stop

# ============================================================
# 策略逻辑（直接从策略文件复制，避免依赖 engine）
# ============================================================

def compute_strategy(df, zone="above"):
    """返回 df + 中间列，方便调试"""
    idx = df.index

    # MA 返回 numpy array，统一转成 Series 才能用 REF/CROSS
    C   = pd.Series(df["Close"].values, index=idx)
    L_arr = pd.Series(df["Low"].values, index=idx)

    ma5  = pd.Series(MA(C.values, 5), index=idx)
    ma20 = pd.Series(MA(C.values, 20), index=idx)
    ma60 = pd.Series(MA(C.values, 60), index=idx)

    ma60_up = ma60 > REF(ma60, 1)
    golden_cross = CROSS(ma5, ma20)
    dead_cross = CROSS(ma20, ma5)

    if zone == "above":
        zone_ok = (ma5 > ma60) & (ma20 > ma60)
    else:
        zone_ok = (ma5 < ma60) & (ma20 < ma60)

    close_up_ma5 = CROSS(C, ma5)
    close_dn_ma5 = CROSS(ma5, C)

    # 状态机（逐一迭代，全部用 .iloc[i] 取值）
    n = len(C)
    buy = np.zeros(n, dtype=bool)
    armed = False
    arm_events = []
    for i in range(n):
        if np.isnan(ma60.iloc[i]):
            arm_events.append(("nan", ""))
            continue
        if golden_cross.iloc[i] and zone_ok.iloc[i] and ma60_up.iloc[i]:
            armed = True
            arm_events.append(("arm", "金叉+区间+MA60↑"))
            continue
        if dead_cross.iloc[i] or (not zone_ok.iloc[i]):
            if armed:
                reason = "死叉" if dead_cross.iloc[i] else "脱离区间"
                arm_events.append(("disarm", reason))
            else:
                arm_events.append(("", ""))
            armed = False
            continue
        if armed and close_up_ma5.iloc[i]:
            buy[i] = True
            armed = False
            arm_events.append(("fire", "Close↑MA5 触发买入"))
            continue
        arm_events.append(("armed" if armed else "", ""))

    # 止盈线
    lines = compute_moving_stop(df)
    prot_adj = pd.Series(lines["rangli_adjusted"].values, index=idx)

    sell_prot = CROSS(prot_adj, C)       # Close 下穿让利修正线
    sell_ma5 = close_dn_ma5

    sell = sell_prot | sell_ma5

    # 回填到 df
    df = df.copy()
    df["ma5"] = ma5
    df["ma20"] = ma20
    df["ma60"] = ma60
    df["ma60_up"] = ma60_up.astype(bool)
    df["golden_cross"] = golden_cross.astype(bool)
    df["dead_cross"] = dead_cross.astype(bool)
    df["zone_ok"] = zone_ok.astype(bool)
    df["close_up_ma5"] = close_up_ma5.astype(bool)
    df["close_dn_ma5"] = close_dn_ma5.astype(bool)
    df["prot_adj"] = prot_adj
    df["buy"] = buy.astype(bool)
    df["sell_prot"] = sell_prot.astype(bool)
    df["sell_ma5"] = sell_ma5.astype(bool)
    df["sell"] = sell.astype(bool)
    df["arm_state"] = [e[0] for e in arm_events]
    df["arm_reason"] = [e[1] for e in arm_events]

    return df


# ============================================================
# 打印
# ============================================================

def print_signals(df, zone_label, code, name=""):
    """打印所有信号日"""
    # 只打印有事件的日期（信号、金叉死叉、武装变化）
    has_event = (
        df["buy"] | df["sell"] | df["golden_cross"] | df["dead_cross"]
        | (df["arm_state"].isin(["arm", "disarm", "fire"]))
        | df["close_up_ma5"] | df["close_dn_ma5"]
        | df["sell_prot"] | df["sell_ma5"]
    )

    # 也包含事件前后各2天
    event_idx = set(df.index[has_event])
    for i, idx in enumerate(df.index):
        if idx in event_idx:
            for j in range(max(0, i - 2), min(len(df) - 1, i + 2)):
                event_idx.add(df.index[j])
    event_idx = sorted(event_idx)

    subset = df.loc[event_idx]

    print(f"\n{'=' * 120}")
    print(f"  {code} {name} — {zone_label}")
    print(f"  数据范围: {df.index[0].date()} ~ {df.index[-1].date()} 共{len(df)}日")
    print(f"  买入信号: {df['buy'].sum()}次  |  卖出信号: {df['sell'].sum()}次")
    print(f"{'=' * 120}")

    # 列说明
    print(f"\n{'日期':<12} {'Close':>7} {'MA5':>7} {'MA20':>7} {'MA60':>7} "
          f"{'MA60↑':>6} {'区间':>4} {'金叉':>4} {'死叉':>4} "
          f"{'C↑MA5':>5} {'C↓MA5':>5} {'prot_adj':>8} {'状态':>6} {'买入':>4} {'卖出':>4} {'卖出原因'}")
    print("-" * 120)

    sell_reasons = []
    for idx in subset.index:
        row = subset.loc[idx]
        d = idx.date()

        gc = "★" if row["golden_cross"] else ""
        dc = "★" if row["dead_cross"] else ""
        cup = "★" if row["close_up_ma5"] else ""
        cdn = "★" if row["close_dn_ma5"] else ""

        # 卖出原因
        reasons = []
        if row["sell_prot"]:
            reasons.append("prot_adj止盈")
        if row["sell_ma5"]:
            reasons.append("MA5止损")
        reason_str = "+".join(reasons) if reasons else ""

        buy_mark = "←买" if row["buy"] else ""
        sell_mark = "←卖" if row["sell"] else ""

        arm = row["arm_state"]
        arm_reason = row["arm_reason"]
        if arm in ("arm", "fire"):
            state = f"🔫{arm}" if arm == "arm" else f"🎯{arm}"
        elif arm == "disarm":
            state = f"❌{arm}"
        elif arm == "armed":
            state = "✓就绪"
        else:
            state = ""

        if arm_reason:
            state += f"({arm_reason})"

        pa_str = f"{row['prot_adj']:.2f}" if not np.isnan(row["prot_adj"]) else ""

        print(f"{str(d):<12} {row['Close']:>7.2f} {row['ma5']:>7.2f} {row['ma20']:>7.2f} {row['ma60']:>7.2f} "
              f"{'Y' if row['ma60_up'] else '':>6} "
              f"{'Y' if row['zone_ok'] else '':>4} "
              f"{gc:>4} {dc:>4} {cup:>5} {cdn:>5} "
              f"{pa_str:>8} {state:<12} {buy_mark:>4} {sell_mark:>4} {reason_str}")

    # 汇总买入卖出配对
    print(f"\n{'=' * 120}")
    print(f"  交易配对 (买入→卖出):")
    print(f"{'=' * 120}")

    buy_dates = df.index[df["buy"]]
    sell_dates = df.index[df["sell"]]

    if len(buy_dates) == 0:
        print("  无买入信号")
        return

    for bi, bdate in enumerate(buy_dates):
        brow = df.loc[bdate]
        # 找下一个卖出
        future_sells = sell_dates[sell_dates > bdate]
        if len(future_sells) > 0:
            sdate = future_sells[0]
            srow = df.loc[sdate]
            ret = (srow["Close"] - brow["Close"]) / brow["Close"] * 100
            hold = (sdate - bdate).days
            print(f"  {bi+1}. 买 {bdate.date()} @{brow['Close']:.2f} → "
                  f"卖 {sdate.date()} @{srow['Close']:.2f}  "
                  f"持{hold}天  {ret:+.2f}%")
        else:
            print(f"  {bi+1}. 买 {bdate.date()} @{brow['Close']:.2f} → (未平仓)")


# ============================================================
# 主入口
# ============================================================

if __name__ == "__main__":
    # 默认值
    stock_code = sys.argv[1] if len(sys.argv) > 1 else "002456"
    zone = sys.argv[2] if len(sys.argv) > 2 else "above"

    if zone not in ("above", "below"):
        print(f"zone 须为 'above' 或 'below'，收到: {zone}")
        sys.exit(1)

    zone_label = "MA60之上金叉" if zone == "above" else "MA60之下金叉"

    # 加载单股
    fpath = resolve_file_path(stock_code)
    if not os.path.exists(fpath):
        print(f"文件不存在: {fpath}")
        sys.exit(1)

    df, code = load_stock(fpath)
    name = getattr(df, "name", "") if hasattr(df, "name") else ""

    print(f"已加载: {code} {name}  {df.index[0].date()} ~ {df.index[-1].date()}  {len(df)}条日线")

    # 跑策略
    result = compute_strategy(df, zone=zone)

    # 打印
    print_signals(result, zone_label, code, name)

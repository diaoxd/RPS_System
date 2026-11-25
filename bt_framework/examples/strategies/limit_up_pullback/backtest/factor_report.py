# -*- coding: utf-8 -*-
"""
V12基线 vs 破MA10清仓 对比 + 因子贡献统计报表

读 trades_v12.pkl（V12基线）与 trades_all.pkl（破MA10清仓），生成一个 Excel：
  sheet1 汇总对比      — 两策略关键指标并列
  sheet2 V12_因子分析  — gene / 涨停数 / 炸板数 / 卖出原因 / 持有天数 分组盈亏
  sheet3 破MA10_因子分析 — 同上（破MA10清仓版）

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/backtest/factor_report.py
"""
import os
from datetime import datetime

import numpy as np
import pandas as pd

BASE = r"c:\tool\RPS市场分析系统\bt_framework"
DIR = os.path.join(BASE, r"examples\strategies\limit_up_pullback\backtest")
REPORTS = r"c:\tool\RPS市场分析系统\reports"


def strip_code(code):
    return code[2:] if code[:2] in ("SH", "SZ", "BJ") else code


def summarize(td):
    """单策略总览指标"""
    win = td[td["profit"] > 0]
    loss = td[td["profit"] <= 0]
    n_buy = td.groupby(["code", "buy_date"]).ngroups  # 唯一买入次数
    return {
        "交易笔数": len(td),
        "买入次数": n_buy,
        "涉及股票数": td["code"].nunique(),
        "盈利笔数": len(win),
        "亏损笔数": len(loss),
        "胜率": f"{len(win)/len(td)*100:.1f}%",
        "总投入(元)": round(td["amount"].sum(), 0),
        "总盈利(元)": round(win["profit"].sum(), 0),
        "总亏损(元)": round(loss["profit"].sum(), 0),
        "净盈亏(元)": round(td["profit"].sum(), 0),
        "笔均盈亏(元)": round(td["profit"].mean(), 0),
        "平均持有天数": round(td["hold_days"].mean(), 1),
        "最大单笔盈利(元)": round(td["profit"].max(), 0),
        "最大单笔亏损(元)": round(td["profit"].min(), 0),
    }


def factor_groups(td):
    """构造各因子的分组（因子名, 取值序列）"""
    hold_bins = [-1, 3, 7, 15, 30, 60, 10**9]
    hold_labels = ["1-3天", "4-7天", "8-15天", "16-30天", "31-60天", "60天+"]
    td = td.copy()
    td["持有天数分箱"] = pd.cut(td["hold_days"], bins=hold_bins, labels=hold_labels)
    return [
        ("涨停数", td["limit_count"].map({0: "0板", 1: "1板", 2: "2板"})),
        ("炸板数", td["zhaban_count"].map({0: "0炸", 1: "1炸", 2: "2炸"})),
        ("基因", td["gene"].map({"single": "单基因", "double": "双基因"})),
        ("卖出原因", td["reason"]),
        ("持有天数", td["持有天数分箱"]),
    ]


def factor_table(td):
    """对每个因子维度做分组盈亏统计，纵向堆叠成一张表"""
    rows = []
    total_net = td["profit"].sum()
    for fname, series in factor_groups(td):
        for val, grp in td.groupby(series, observed=True, dropna=True):
            if len(grp) == 0:
                continue
            win = grp[grp["profit"] > 0]
            loss = grp[grp["profit"] <= 0]
            net = grp["profit"].sum()
            rows.append({
                "因子": fname,
                "取值": str(val),
                "笔数": len(grp),
                "盈利笔": len(win),
                "亏损笔": len(loss),
                "胜率": f"{len(win)/len(grp)*100:.1f}%",
                "总盈利(元)": round(win["profit"].sum(), 0),
                "总亏损(元)": round(loss["profit"].sum(), 0),
                "净盈亏(元)": round(net, 0),
                "笔均盈亏(元)": round(grp["profit"].mean(), 0),
                "贡献占比": f"{net/total_net*100:.1f}%" if total_net else "-",
            })
    return pd.DataFrame(rows)


def main():
    v12 = pd.read_pickle(os.path.join(DIR, "trades_v12.pkl"))
    ma10 = pd.read_pickle(os.path.join(DIR, "trades_all.pkl"))
    print(f"V12基线 {len(v12)} 笔 / 破MA10清仓 {len(ma10)} 笔")

    os.makedirs(os.path.normpath(REPORTS), exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = os.path.normpath(os.path.join(REPORTS, f"涨停回调_V12vs破MA10_因子报表_{ts}.xlsx"))

    # ── 汇总对比 ──
    s_v12 = summarize(v12)
    s_ma10 = summarize(ma10)
    cmp_df = pd.DataFrame({
        "指标": list(s_v12.keys()),
        "V12基线": list(s_v12.values()),
        "破MA10清仓": list(s_ma10.values()),
    })

    # ── 因子分析 ──
    f_v12 = factor_table(v12)
    f_ma10 = factor_table(ma10)

    with pd.ExcelWriter(out, engine="openpyxl") as writer:
        cmp_df.to_excel(writer, sheet_name="汇总对比", index=False)
        f_v12.to_excel(writer, sheet_name="V12_因子分析", index=False)
        f_ma10.to_excel(writer, sheet_name="破MA10_因子分析", index=False)

    print(f"\n导出完成 → {out}")
    print("\n===== 汇总对比 =====")
    for k in s_v12:
        print(f"  {k:<12s}  V12={str(s_v12[k]):>14s}   破MA10={str(s_ma10[k]):>14s}")


if __name__ == "__main__":
    main()

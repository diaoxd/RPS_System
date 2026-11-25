# -*- coding: utf-8 -*-
"""
阶段4 - 全量回测导出（交易记录 + 按股票盈亏分析）

读 trades.pkl（阶段3产出），导出 Excel：
  sheet1 交易明细    — 每笔买卖
  sheet2 股票盈亏排名 — 按 code 汇总净盈亏排序
  sheet3 信号分析    — 各信号(7.1/7.2/...)笔数/盈亏/胜率
  sheet4 卖出原因    — 各原因笔数/盈亏
  sheet5 汇总        — 总览指标

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/backtest/export_excel.py
"""
import os
import sys
from datetime import datetime

import pandas as pd

BASE = r"c:\tool\RPS市场分析系统\bt_framework"
TRADES = os.path.join(BASE, r"examples\strategies\limit_up_pullback\backtest\trades_all.pkl")
REPORTS = r"c:\tool\RPS市场分析系统\reports"


def strip_code(code):
    """SH600888 → 600888"""
    return code[2:] if code[:2] in ("SH", "SZ", "BJ") else code


def main():
    tag = sys.argv[1] if len(sys.argv) > 1 else ""  # 可选信号标签，如 7.3.1
    td = pd.read_pickle(TRADES)
    td = td.sort_values(["buy_date", "code"]).reset_index(drop=True)
    print(f"加载交易 {len(td)} 笔")

    os.makedirs(os.path.normpath(REPORTS), exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    name = f"涨停回调_交易记录_{tag}_{ts}.xlsx" if tag else f"涨停回调_交易记录_{ts}.xlsx"
    out = os.path.normpath(os.path.join(REPORTS, name))

    # ── 交易明细 ──
    detail = pd.DataFrame({
        "股票代码": td["code"].map(strip_code),
        "信号": td["signal"],
        "级别": td["level"],
        "买入日期": td["buy_date"].dt.date,
        "买入时间": td["buy_time"].dt.strftime("%H:%M"),
        "买入价": td["buy_price"],
        "卖出日期": td["sell_date"].dt.date,
        "卖出价": td["sell_price"],
        "卖出比例": (td["sell_ratio"] * 100).round(1).astype(str) + "%",
        "投入金额": td["amount"].astype(int),
        "盈亏(元)": td["profit"].round(0),
        "盈亏率": (td["profit"] / td["amount"] * 100).round(2),
        "持有天数": td["hold_days"],
        "卖出原因": td["reason"],
    })

    # ── 按股票盈亏排名 ──
    g = td.groupby("code")
    stock_rows = []
    for code, grp in g:
        win = (grp["profit"] > 0).sum()
        loss = (grp["profit"] <= 0).sum()
        stock_rows.append({
            "股票代码": strip_code(code),
            "交易笔数": len(grp),
            "盈利笔": int(win),
            "亏损笔": int(loss),
            "胜率": f"{win/len(grp)*100:.1f}%",
            "总盈利(元)": grp[grp["profit"] > 0]["profit"].sum().round(0),
            "总亏损(元)": grp[grp["profit"] <= 0]["profit"].sum().round(0),
            "净盈亏(元)": grp["profit"].sum().round(0),
            "笔均盈亏(元)": grp["profit"].mean().round(0),
        })
    stock_df = pd.DataFrame(stock_rows).sort_values("净盈亏(元)", ascending=False)
    stock_df.insert(0, "排名", range(1, len(stock_df) + 1))

    # ── 信号分析 ──
    sig_rows = []
    for name, grp in td.groupby("signal"):
        win = (grp["profit"] > 0).sum()
        sig_rows.append({
            "信号": name,
            "笔数": len(grp),
            "胜率": f"{win/len(grp)*100:.1f}%",
            "净盈亏(元)": grp["profit"].sum().round(0),
            "笔均盈亏(元)": grp["profit"].mean().round(0),
        })
    sig_df = pd.DataFrame(sig_rows).sort_values("净盈亏(元)", ascending=False)

    # ── 卖出原因 ──
    rsn_rows = []
    for name, grp in td.groupby("reason"):
        rsn_rows.append({
            "卖出原因": name,
            "笔数": len(grp),
            "净盈亏(元)": grp["profit"].sum().round(0),
            "笔均盈亏(元)": grp["profit"].mean().round(0),
        })
    rsn_df = pd.DataFrame(rsn_rows).sort_values("净盈亏(元)", ascending=False)

    # ── 汇总 ──
    win = td[td["profit"] > 0]
    summary = pd.DataFrame({
        "指标": ["交易笔数", "盈利笔数", "亏损笔数", "胜率",
                 "总盈亏(元)", "平均单笔盈亏(元)", "平均持有天数",
                 "盈利股票数", "亏损股票数"],
        "数值": [
            len(td), len(win), len(td) - len(win), f"{len(win)/len(td)*100:.1f}%",
            round(td["profit"].sum(), 0), round(td["profit"].mean(), 0),
            f"{td['hold_days'].mean():.1f}",
            int((stock_df["净盈亏(元)"] > 0).sum()),
            int((stock_df["净盈亏(元)"] <= 0).sum()),
        ],
    })

    with pd.ExcelWriter(out, engine="openpyxl") as writer:
        detail.to_excel(writer, sheet_name="交易明细", index=False)
        stock_df.to_excel(writer, sheet_name="股票盈亏排名", index=False)
        sig_df.to_excel(writer, sheet_name="信号分析", index=False)
        rsn_df.to_excel(writer, sheet_name="卖出原因", index=False)
        summary.to_excel(writer, sheet_name="汇总", index=False)

    print(f"\n导出完成 → {out}")
    print(f"  交易 {len(td)} 笔 / 涉及 {len(stock_df)} 只股票")
    print(f"  总盈亏 {td['profit'].sum():+,.0f}  胜率 {len(win)/len(td):.1%}")
    print("\n信号盈亏排名：")
    for _, r in sig_df.iterrows():
        print(f"  {r['信号']:<6s} {r['笔数']:>4d}笔  {r['净盈亏(元)']:>+12,.0f}  胜率{r['胜率']:>6s}")


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""V12c 涨停回调策略回测报告导出：交易明细 + 策略 + 子策略 + 限制条件

读 trades_all.pkl（当前=关锚点乖离率过滤后结果），输出 4 个 sheet 的 xlsx。
用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/backtest/export_v12c_report.py
"""
import os
import re
import pandas as pd
import numpy as np

PROJECT = r"c:\tool\RPS市场分析系统"
BASE = os.path.join(PROJECT, "bt_framework")
SDIR = os.path.join(BASE, "examples", "strategies", "limit_up_pullback")
BDIR = os.path.join(SDIR, "backtest")
STOCK_NAMES = os.path.join(PROJECT, r"回测\display\kline-web\js\data\stock-name-dictionary.js")
OUT = os.path.join(BDIR, "V12c策略回测报告.xlsx")

TRADES = os.path.join(BDIR, "trades_all.pkl")
SIGNALS = os.path.join(SDIR, "signal", "signals.pkl")
DAILY = os.path.join(BASE, "data", "stock_daily_enhanced.pkl")


def strip_code(code):
    return code[2:] if code[:2] in ("SH", "SZ", "BJ") else code


def load_names():
    names = {}
    if os.path.exists(STOCK_NAMES):
        with open(STOCK_NAMES, "r", encoding="utf-8") as f:
            for m in re.finditer(r"'(\d+)':\s*'([^']*)'", f.read()):
                names[m.group(1)] = m.group(2)
    return names


def load_trades_with_anchor():
    """trades_all.pkl 关联锚点乖离率（锚点日收盘/日线MA60-1）"""
    sig = pd.read_pickle(SIGNALS)
    daily = pd.read_pickle(DAILY)
    sig["sdate"] = pd.to_datetime(sig["signal_time"]).dt.normalize()
    sig["limit_date"] = pd.to_datetime(sig["limit_date"])
    sub = daily[["code", "date", "Close", "ma60"]].copy()
    sub["date"] = pd.to_datetime(sub["date"])
    anch = (sig[["code", "limit_date"]].rename(columns={"limit_date": "date"})
            .merge(sub, on=["code", "date"], how="left"))
    sig["a_dev"] = (anch["Close"] / anch["ma60"] - 1).values
    key = sig[["code", "sdate", "a_dev"]].drop_duplicates(subset=["code", "sdate"])
    td = pd.read_pickle(TRADES)
    td["buy_date"] = pd.to_datetime(td["buy_date"])
    return td.merge(key, left_on=["code", "buy_date"], right_on=["code", "sdate"], how="left")


def grp3(d):
    if pd.isna(d):
        return "X  ma60缺失"
    if d < 0.10:
        return "A  低于下限<10%"
    if d <= 0.30:
        return "B  正常10~30%"
    return "C  高于上限>30%"


def grp6(d):
    if pd.isna(d):
        return "X  ma60缺失"
    if d < 0:
        return "A1 <0%(MA60下方)"
    if d < 0.05:
        return "A2 0~5%"
    if d < 0.10:
        return "A3 5~10%"
    if d <= 0.30:
        return "B  10~30%"
    if d <= 0.50:
        return "C1 30~50%"
    return "C2 >50%"


def group_stat(df):
    n_buy = df[["code", "buy_date"]].drop_duplicates().shape[0]
    n_tr = len(df)
    win = (df["profit"] > 0).mean() * 100
    tot = df["profit"].sum()
    inv = df["amount"].sum()
    avg = df["profit"].mean()
    ret = tot / inv * 100 if inv else 0.0
    return {
        "买入次数": n_buy, "交易笔数": n_tr, "胜率%": round(win, 1),
        "总盈亏": round(tot, 0), "实际投入": round(inv, 0),
        "收益率%": round(ret, 2), "平均单笔": round(avg, 0),
    }


def style(ws, widths=None):
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="DDEBF7")
        cell.alignment = Alignment(horizontal="center", vertical="center")
    for i, col in enumerate(ws.columns, 1):
        max_len = max(len(str(c.value)) if c.value is not None else 0 for c in col)
        ws.column_dimensions[get_column_letter(i)].width = min(max(max_len + 2, 8), 40)
    if widths:
        for i, w in widths.items():
            ws.column_dimensions[get_column_letter(i)].width = w


def main():
    names = load_names()
    td = load_trades_with_anchor()
    td["grp3"] = td["a_dev"].apply(grp3)
    td["grp6"] = td["a_dev"].apply(grp6)

    # ── Sheet1 交易明细 ──
    rows = []
    for _, r in td.iterrows():
        code = strip_code(r["code"])
        amount = float(r["amount"]); sell_ratio = float(r["sell_ratio"]); profit = float(r["profit"])
        pnl_pct = profit / (amount * sell_ratio) * 100 if sell_ratio > 0 else 0.0
        rows.append({
            "代码": code, "名称": names.get(code, ""), "信号": r["signal"], "级别": r["level"],
            "基因": r["gene"], "涨停数": int(r["limit_count"]), "炸板数": int(r["zhaban_count"]),
            "买入日期": pd.Timestamp(r["buy_date"]).strftime("%Y-%m-%d"),
            "买入价": round(float(r["buy_price"]), 3),
            "卖出日期": pd.Timestamp(r["sell_date"]).strftime("%Y-%m-%d"),
            "卖出价": round(float(r["sell_price"]), 3),
            "卖出比例": round(sell_ratio, 3),
            "买入金额": round(amount, 0),
            "盈亏": round(profit, 2),
            "收益率%": round(pnl_pct, 2),
            "持有天数": int(r["hold_days"]),
            "卖出原因": r["reason"],
            "锚点乖离率%": round(float(r["a_dev"]) * 100, 2) if pd.notna(r["a_dev"]) else "",
            "锚点乖离率档": r["grp6"],
        })
    detail = pd.DataFrame(rows)

    # ── Sheet2 策略 ──
    strategy = [
        ["策略名称", "涨停回调 V12c（路径B：0.192 条件单）"],
        ["信号版本", "V9（仅保留「破0.192条件单」路径，SKDJ金叉已排除）"],
        ["", ""],
        ["买入规则", "跌破 r192 挂条件单 @r192，10 天有效，盘中 High≥r192 成交一次"],
        ["", "跳空高开(Open>r192)：按开盘价成交；一字涨停：作废不顺延"],
        ["", "r192 = bottom + 0.192 × (top - bottom)，top=锚点结构最高价，bottom=下沿"],
        ["", "下沿 bottom = min(开盘, 前收, 当天最低价)"],
        ["", "挂单日至成交日收盘跌破 bottom → 标记 break_bottom=True(破下沿)"],
        ["", ""],
        ["卖出规则", "v12c_upper_shadow（V12 基线 + 周线长上影线提前清仓）"],
        ["", ""],
        ["关键参数", "COND_DAYS=10, WIN_DAYS=15, 每笔固定30000(unlimited), FEE=0.001"],
        ["", "买入乖离率上限20%(下限已关)；锚点乖离率过滤(已关)"],
        ["", "周线高位阈值50%；长上影阈值(周高-周收)/周开>20%"],
        ["", ""],
        ["回测结果", "交易8069笔 / 买入4123次"],
        ["", "总盈亏 +2,051,289 / 胜率64.6% / 平均单笔+254 / 平均持有13.9天"],
        ["", "实际投入123,813,690 / 收益率+1.66%(unlimited分母口径)"],
    ]
    strat = pd.DataFrame(strategy, columns=["项目", "内容"])

    # ── Sheet3 子策略 ──
    sub_rule = [
        ["子策略key", "v12c_upper_shadow"],
        ["名称", "V12c长上影（V12基线 + 周线长上影线提前清仓）"],
        ["", ""],
        ["新增规则", "周线长上影线：周末收盘，(周最高-周收盘)/周开盘 > 20% → 全清"],
        ["", "优先级高于蓝柱止损，防止冲高回落拖到蓝柱才走"],
        ["", ""],
        ["继承规则", "V12基线：硬止损5% / 蓝柱止损 / 回落破位双锁 / 定额止盈+10%/+20% / 跌破MA20清仓"],
    ]
    sub_desc = pd.DataFrame(sub_rule, columns=["项目", "内容"])
    reason_dist = (td.groupby("reason")["profit"]
                   .agg(笔数="count", 总盈亏="sum", 平均单笔="mean")
                   .reset_index().sort_values("笔数", ascending=False))
    reason_dist["总盈亏"] = reason_dist["总盈亏"].round(0)
    reason_dist["平均单笔"] = reason_dist["平均单笔"].round(0)

    # ── Sheet4 限制条件 ──
    filters = [
        ["fake_stop", "假止盈剔除", "开", "-", "剔除未达止盈的假信号"],
        ["dynamic_pos", "动态仓位", "开", "现金×90%÷当天剩余信号数", "信号少→重仓、信号多→轻仓"],
        ["weekly_filter", "周线MA20>MA10排除", "关", "-", "买入日所属周MA20>MA10则排除"],
        ["zhaban_filter", "2连板次日炸板排除", "开", "-", "2连板(前1日涨停)+次日炸板剔除"],
        ["ma_deviation_filter", "买入价偏离周线均线>30%排除", "关", "30%", "price>min(周MA20,MA60)×1.30不买"],
        ["anchor_deviation_filter", "锚点乖离率10-30%过滤", "关(本次)", "10%~30%", "锚点日收盘/日线MA60-1∈[10%,30%]，误杀已关"],
        ["buy_ma60_filter", "买入乖离率过滤", "开(下限关)", "上限20%", "买入日收盘/MA60-1≤20%；下限已关(条件单r192偏低)"],
        ["ma10_dead_ma20", "买入日MA10死叉MA20排除", "开", "-", "中期死叉排除防接飞刀"],
        ["weekly_high_exclude", "锚点前10周涨>50%排除", "开", "50%", "防高位接盘"],
    ]
    filt = pd.DataFrame(filters, columns=["开关", "名称", "状态", "参数", "说明"])

    # 锚点乖离率分组统计
    g3_rows = [group_stat(td[td["grp3"] == g]) for g in
               ["A  低于下限<10%", "B  正常10~30%", "C  高于上限>30%", "X  ma60缺失"]]
    g3_df = pd.DataFrame(g3_rows)
    g3_df.insert(0, "分组", ["A 低于下限<10%", "B 正常10~30%", "C 高于上限>30%", "X ma60缺失"])

    g6_rows = [group_stat(td[td["grp6"] == g]) for g in
               ["A1 <0%(MA60下方)", "A2 0~5%", "A3 5~10%", "B  10~30%", "C1 30~50%", "C2 >50%"]]
    g6_df = pd.DataFrame(g6_rows)
    g6_df.insert(0, "分组", ["A1 <0%(MA60下方)", "A2 0~5%", "A3 5~10%", "B 10~30%", "C1 30~50%", "C2 >50%"])

    with pd.ExcelWriter(OUT, engine="openpyxl") as w:
        detail.to_excel(w, sheet_name="交易明细", index=False)
        strat.to_excel(w, sheet_name="策略", index=False)
        sub_desc.to_excel(w, sheet_name="子策略", index=False)
        reason_dist.to_excel(w, sheet_name="子策略-卖出原因", index=False)
        filt.to_excel(w, sheet_name="限制条件", index=False)
        g3_df.to_excel(w, sheet_name="限制条件-分组统计", index=False)
        g6_df.to_excel(w, sheet_name="限制条件-细分统计", index=False)

        for ws in w.book.worksheets:
            style(ws)

    total = td["profit"].sum()
    win = (td["profit"] > 0).sum()
    print(f"已导出: {OUT}")
    print(f"  交易 {len(td)} 笔 / 买入 {td[['code','buy_date']].drop_duplicates().shape[0]} 次")
    print(f"  总盈亏 {total:+,.0f} / 胜率 {win/len(td):.1%}")
    print(f"  7 个 sheet: 交易明细 | 策略 | 子策略 | 子策略-卖出原因 | 限制条件 | 限制条件-分组统计 | 限制条件-细分统计")


if __name__ == "__main__":
    main()

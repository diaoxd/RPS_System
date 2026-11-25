# -*- coding: utf-8 -*-
"""
涨停回调买入模型 —— 策略内容 + 回测结果汇总对比 Excel

汇总三份单独回测（7.3.1 / 7.3.2 / 7.3.3 各 10w/只）的策略规则与统计结果，
生成一份对比 Excel 便于对照通达信验证。

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/backtest/export_summary.py
"""
import glob
import os
import sys
from datetime import datetime

import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")

REPORTS = r"c:\tool\RPS市场分析系统\reports"
SIGNALS = ["7.3.1", "7.3.2", "7.3.3"]

# ── 资金约束统计（来自 trade_sim.py 跑批输出，Excel 内未含） ──
# 字段：信号数 / 买入次数 / 每日上限跳过 / 同股重复跳过 / 资金不足跳过 / 一字涨停跳过 / 峰值占用(元)
META = {
    "7.3.1": {"signal_count": 70, "bought": 67, "skip_daily": 1, "skip_dup": 2, "skip_cash": 0, "skip_yizi": 0, "peak": 300000},
    "7.3.2": {"signal_count": 1205, "bought": 353, "skip_daily": 107, "skip_dup": 47, "skip_cash": 693, "skip_yizi": 5, "peak": 750000},
    "7.3.3": {"signal_count": 500, "bought": 186, "skip_daily": 1, "skip_dup": 6, "skip_cash": 304, "skip_yizi": 3, "peak": 350000},
}

CAPITAL = 300000   # 本金
POSITION = 50000   # 每只仓位（本次测试）


def load_sig(sig):
    """读某信号的已导出 Excel，返回 (文件路径, 各sheet字典)"""
    matches = sorted(glob.glob(os.path.join(REPORTS, f"涨停回调_交易记录_{sig}_*.xlsx")))
    if not matches:
        return None, None
    path = matches[-1]
    return path, pd.read_excel(path, sheet_name=None)


def _col(data, sig, key):
    return data[sig]["summary"].get(key)


def main():
    # 加载三份回测 Excel
    data = {}
    for sig in SIGNALS:
        path, xl = load_sig(sig)
        if xl is None:
            print(f"[警告] 未找到 {sig} 的 Excel")
            continue
        data[sig] = {
            "summary": xl["汇总"].set_index("指标")["数值"].to_dict(),
            "reason": xl["卖出原因"].set_index("卖出原因")["笔数"].to_dict() if "卖出原因" in xl else {},
        }
    if len(data) != 3:
        print(f"[错误] 只找到 {len(data)}/3 份报告，请先跑 export_excel.py")
        return

    # ── Sheet1 策略规则 ──
    rules = [
        ("模型", "涨停回调买入模型（三阶段：选股涨停基因 → 回调缩量 → 分钟金叉信号 → 交易模拟）"),
        ("数据口径", "全链路前复权；日线 stock_daily_enhanced.pkl；分钟 60/15/5"),
        ("", ""),
        ("阶段1 选股 1.1 涨停", "主板(600/601/603/605/000/001/002/003)涨幅≥9.8%；创业/科创/北证(300/301/688/920/83/87/88)涨幅>10%且上影<3%"),
        ("阶段1 选股 1.2 基因", "涨停日前11交易日内有涨停(single)/连续2涨停(double)/无(None剔除)"),
        ("阶段1 选股 标识涨停", "涨停日下一天也涨停→跳过（连板中，只用断板日）"),
        ("阶段1 选股 追高过滤", "追高标记(后续涨停日最高价相对前11天最低点涨幅>35%)仅用于 7.3.3 过滤；7.3.1/7.3.2 放开"),
        ("阶段1 选股 1.3 回调三档", "盘中破MA20→剔除；收盘破MA10→deep；盘中破MA10→mid；否则shallow"),
        ("阶段1 选股 1.4 缩量", "回调期最小量 < 涨停日/断板日天量的一半"),
        ("阶段1 选股 1.5 量价", "回调期出现放量上涨日(pct>0且量>MA(vol,5)&MA(vol,60))且其前一天MA10、MA20双升"),
        ("阶段2 信号", "涨停后11个交易日窗口内，60分钟优先(7.1/7.1.1/7.2/7.3)，其次15分钟(7.4)，再次日线"),
        ("阶段2 信号 金叉判定", "MA5金叉MA10；金叉判断 ma5/ma10 四舍五入到分，避免浮点误差导致的假金叉"),
        ("阶段3 交易 仓位", f"每只 {POSITION:,} 元（position_override）"),
        ("阶段3 交易 约束", f"本金 {CAPITAL:,} 元；每天最多3只；同股不重复持仓"),
        ("阶段3 交易 买入", "信号后下一根K线开盘价（60分钟信号=下一根60分钟K线）"),
        ("阶段3 交易 止损", "跌破买入价 5% 全仓"),
        ("阶段3 交易 止盈", "冲高回落(high-close > close*5%)且非强势涨停(涨停+换手≤10%)→出50%；出50%后收盘破MA5→清仓剩余"),
        ("阶段3 交易 手续费", "单边 0.1%"),
    ]
    df_rules = pd.DataFrame(rules, columns=["项目", "规则说明"])

    # ── Sheet2 信号定义对比 ──
    df_sig = pd.DataFrame({
        "信号": ["共同前提", "7.3.1", "7.3.2", "7.3.3"],
        "级别": ["60分钟", "60分钟", "60分钟", "60分钟"],
        "均线条件": ["MA5上穿MA10 且 MA20>MA60", "MA5金叉MA10 + MA20>MA60", "MA5金叉MA10 + MA20>MA60", "MA5金叉MA10 + MA20>MA60"],
        "金叉时价格位置": ["—", "价格 < MA60", "MA60 ≤ 价格 ≤ MA20", "价格 > MA20"],
        "含义": ["回踩后的重新启动信号", "深回调（均线下方抢反弹，趋势偏弱）", "中回调（回踩均线不破，健康买点）", "浅回调/追涨（已站上MA20，追高性质强）"],
    })

    # ── Sheet3 回测结果对比 ──
    def mk_row(label, getter):
        return {"指标": label, **{sig: getter(sig) for sig in SIGNALS}}

    rows_result = [
        mk_row("信号数", lambda s: META[s]["signal_count"]),
        mk_row("买入次数", lambda s: META[s]["bought"]),
        mk_row("交易笔数", lambda s: _col(data, s, "交易笔数")),
        mk_row("总盈亏(元)", lambda s: _col(data, s, "总盈亏(元)")),
        mk_row("收益率(=总盈亏/30w)", lambda s: f"{_col(data, s, '总盈亏(元)') / CAPITAL:.2%}"),
        mk_row("胜率", lambda s: _col(data, s, "胜率")),
        mk_row("平均单笔盈亏(元)", lambda s: _col(data, s, "平均单笔盈亏(元)")),
        mk_row("平均持有天数", lambda s: _col(data, s, "平均持有天数")),
        mk_row("盈利股票数", lambda s: _col(data, s, "盈利股票数")),
        mk_row("亏损股票数", lambda s: _col(data, s, "亏损股票数")),
    ]
    df_result = pd.DataFrame(rows_result)

    # ── Sheet4 资金约束分析 ──
    rows_cash = [
        mk_row("信号数", lambda s: META[s]["signal_count"]),
        mk_row("买入次数", lambda s: META[s]["bought"]),
        mk_row("实际参与率", lambda s: f"{META[s]['bought']/META[s]['signal_count']:.1%}"),
        mk_row("资金不足跳过", lambda s: META[s]["skip_cash"]),
        mk_row("每日上限跳过", lambda s: META[s]["skip_daily"]),
        mk_row("同股重复跳过", lambda s: META[s]["skip_dup"]),
        mk_row("一字涨停跳过", lambda s: META[s]["skip_yizi"]),
        mk_row("峰值占用(元)/本金30w", lambda s: f"{META[s]['peak']:,}"),
    ]
    df_cash = pd.DataFrame(rows_cash)

    # ── Sheet5 卖出原因对比 ──
    reason_set = ["止损", "止盈50%", "破MA5清仓", "到期平仓"]
    rows_reason = [
        {"卖出原因": r, **{sig: data[sig]["reason"].get(r, 0) for sig in SIGNALS}}
        for r in reason_set
    ]
    df_reason = pd.DataFrame(rows_reason)

    # ── 写 Excel ──
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = os.path.join(REPORTS, f"涨停回调_策略与回测汇总_{ts}.xlsx")
    with pd.ExcelWriter(out, engine="openpyxl") as writer:
        df_rules.to_excel(writer, sheet_name="1策略规则", index=False)
        df_sig.to_excel(writer, sheet_name="2信号定义", index=False)
        df_result.to_excel(writer, sheet_name="3回测结果对比", index=False)
        df_cash.to_excel(writer, sheet_name="4资金约束分析", index=False)
        df_reason.to_excel(writer, sheet_name="5卖出原因对比", index=False)

    print(f"汇总导出完成 → {out}")
    print("\n【回测结果对比】")
    print(df_result.to_string(index=False))
    print("\n【资金约束分析】")
    print(df_cash.to_string(index=False))
    print("\n【卖出原因对比】")
    print(df_reason.to_string(index=False))


if __name__ == "__main__":
    main()

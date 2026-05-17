# -*- coding: utf-8 -*-
"""
涨停箱体突破 + 分层仓位管理 — 回测运行脚本（增强版）。

买入: 最近箱体内第1/2/3个涨停/炸板K线最高价被上穿（CROSS）
卖出: 分层仓位管理:
      1. 利润+10%/+20%/+30% 各卖10%原始仓位
      2. 长上影线/大阴包阳（互斥）卖30%
      3. 跌破MA5卖30%（回补机制）
      4. MA20收复加仓/MA20最终清仓
费用: 手续费+印花税 千分之1.5 (双边各0.075%)
资金: 100万初始, 单票10%仓位上限, 复利计算

新增:
  - 规则有效性统计（前向N日收益分析）
  - 支持部分平仓的正确交易配对
  - 兼容 KLine-Web 导出

用法:
    cd c:/tool/RPS市场分析系统
    python bt_framework/examples/run_box_breakout_position_mgmt.py
"""

import json
import os
import sys
from collections import defaultdict
from datetime import datetime

import numpy as np
import pandas as pd
import requests

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _PROJECT_ROOT)

from SqlServerUtil import DBHelper
from bt_framework.engine import BacktestEngine
from bt_framework.block_pool import BlockPoolSelector
from bt_framework.examples.strategies.box_breakout_position_strategy import BoxBreakoutPositionStrategy


# 买入原因编码 → 中文描述（与 export_backtest_for_kline.py 保持一致）
BUY_REASON_MAP_INVERT = {
    "signal": "箱体突破买入",
    "箱体突破": "箱体突破买入",
    "ma5_recovery": "MA5回补(30%)",
    "ma20_recovery_4pct": "MA20收复加仓(40%)",
    "ma20_recovery_1pct": "MA20收复加仓(10%)",
}


def load_sqlserver_config():
    cfg_path = os.path.join(_PROJECT_ROOT, "project_config.json")
    with open(cfg_path, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    sql = cfg.get("sqlserver", {})
    return {
        "host": sql.get("host", "127.0.0.1"),
        "database": sql.get("database", "tdx"),
        "user": sql.get("user", "sa"),
        "password": sql.get("password", ""),
    }


# ============================================================
# 交易配对（支持部分平仓）
# ============================================================
def _pair_trades_with_partial_fills(trades):
    """FIFO 配对买卖，支持部分平仓：一个 buy 可以被多次 sell 消耗。"""
    buy_queue = {}  # code → [(buy_trade, remaining_shares)]
    closed_trades = []
    open_buys = []

    for t in trades:
        if t.action == "buy":
            buy_queue.setdefault(t.code, []).append([t, t.shares])
        elif t.action == "sell":
            if t.code not in buy_queue or not buy_queue[t.code]:
                continue
            sell_remaining = t.shares
            while sell_remaining > 0 and buy_queue[t.code]:
                buy_rec, buy_remaining = buy_queue[t.code][0]
                if buy_remaining <= sell_remaining:
                    # 这笔 buy 完全消耗
                    buy_queue[t.code].pop(0)
                    matched_shares = buy_remaining
                    sell_remaining -= buy_remaining
                else:
                    # 部分消耗 buy
                    buy_queue[t.code][0][1] -= sell_remaining
                    matched_shares = sell_remaining
                    sell_remaining = 0
                # 记录一笔交易对（附股数信息）
                closed_trades.append((buy_rec, t, matched_shares))

    for code, buys in buy_queue.items():
        for buy_rec, remaining in buys:
            open_buys.append((buy_rec, remaining))

    closed_trades.sort(key=lambda x: x[0].date)
    return closed_trades, open_buys


# ============================================================
# 规则有效性分析
# ============================================================
def _analyze_rule_effectiveness(closed_trades, trades, data):
    """
    对每条仓位管理规则做前向N日分析，评估有效性。

    卖出信号有效性：
      - 如果卖出后价格继续下跌 → 卖出有效（抓住高点）
      - 如果卖出后价格反弹上涨 → 卖出无效（卖飞了）

    买入信号有效性：
      - 如果买入后价格上涨 → 买入有效
      - 如果买入后价格下跌 → 买入无效
    """
    FORWARD_DAYS = [5, 10, 20]

    # 按原因分组统计
    sell_reason_stats = defaultdict(lambda: {
        "count": 0, "total_pnl": 0.0, "total_pnl_pct": 0.0,
        "hold_days": [], "shares_list": [],
        "forward": {d: {"higher": 0, "lower": 0, "total": 0, "avg_pct": 0.0, "pcts": []}
                    for d in FORWARD_DAYS},
    })

    buy_reason_stats = defaultdict(lambda: {
        "count": 0,
        "forward": {d: {"higher": 0, "lower": 0, "total": 0, "avg_pct": 0.0, "pcts": []}
                    for d in FORWARD_DAYS},
    })

    # 为每笔交易计算前向收益
    for t in trades:
        reason = getattr(t, "reason", "unknown")
        code = t.code
        trade_date = pd.Timestamp(t.date)
        trade_price = t.price

        if code not in data:
            continue

        df = data[code]
        # 找到交易日在 df 中的位置
        if trade_date not in df.index:
            continue
        idx = df.index.get_loc(trade_date)

        if t.action == "sell":
            stats = sell_reason_stats[reason]
            stats["count"] += 1
            stats["total_pnl"] += getattr(t, "pnl", 0) or 0
            stats["hold_days"].append(getattr(t, "hold_days", 0) or 0)
            stats["shares_list"].append(t.shares)

            # 前向分析：卖出后N日价格变化
            for d in FORWARD_DAYS:
                future_idx = idx + d
                if future_idx >= len(df):
                    continue
                future_close = float(df.iloc[future_idx]["Close"])
                future_low = float(df.iloc[future_idx]["Low"])
                pct_change = (future_close - trade_price) / trade_price * 100
                max_drop = (future_low - trade_price) / trade_price * 100

                fd = stats["forward"][d]
                fd["total"] += 1
                fd["pcts"].append(pct_change)
                if future_close > trade_price:
                    fd["higher"] += 1  # 卖飞了（卖出后涨了）
                else:
                    fd["lower"] += 1   # 卖对了（卖出后跌了）

        elif t.action == "buy":
            stats = buy_reason_stats[reason]
            stats["count"] += 1

            for d in FORWARD_DAYS:
                future_idx = idx + d
                if future_idx >= len(df):
                    continue
                future_close = float(df.iloc[future_idx]["Close"])
                future_high = float(df.iloc[future_idx]["High"])
                pct_change = (future_close - trade_price) / trade_price * 100

                fd = stats["forward"][d]
                fd["total"] += 1
                fd["pcts"].append(pct_change)
                if future_close > trade_price:
                    fd["higher"] += 1  # 买对了（买入后涨了）
                else:
                    fd["lower"] += 1   # 买错了（买入后跌了）

    # 计算平均值
    for stats_dict in [sell_reason_stats, buy_reason_stats]:
        for reason, stats in stats_dict.items():
            for d in FORWARD_DAYS:
                fd = stats["forward"][d]
                if fd["pcts"]:
                    fd["avg_pct"] = sum(fd["pcts"]) / len(fd["pcts"])
                del fd["pcts"]  # 释放内存

    return sell_reason_stats, buy_reason_stats


def _print_rule_effectiveness(sell_stats, buy_stats):
    """打印规则有效性分析"""

    print(f"\n{'=' * 120}")
    print("  规则有效性分析 — 前向N日收益")
    print(f"{'=' * 120}")

    # ── 卖出规则 ──
    print(f"\n  ── 卖出规则有效性（卖出后价格下跌=有效, 卖出后价格上涨=卖飞）──")
    print(f"  {'规则':<24s} {'笔数':>5s} {'总盈亏':>10s} {'均盈亏%':>7s} {'持仓天':>6s} "
          f"{'5D有效%':>8s} {'5D均%':>7s} {'10D有效%':>8s} {'10D均%':>7s} {'20D有效%':>8s} {'20D均%':>7s}")
    print(f"  {'─' * 118}")

    for reason in sorted(sell_stats.keys()):
        stats = sell_stats[reason]
        if stats["count"] == 0:
            continue
        avg_pnl_pct = stats["total_pnl_pct"] / stats["count"] if stats["count"] > 0 else 0
        avg_hold = sum(stats["hold_days"]) / len(stats["hold_days"]) if stats["hold_days"] else 0
        avg_pnl = stats["total_pnl"] / stats["count"] if stats["count"] > 0 else 0

        def _eff_str(fd):
            if fd["total"] == 0:
                return "-", "-"
            eff = fd["lower"] / fd["total"] * 100
            return f"{eff:5.1f}%", f"{fd['avg_pct']:+6.2f}%"

        e5, a5 = _eff_str(stats["forward"][5])
        e10, a10 = _eff_str(stats["forward"][10])
        e20, a20 = _eff_str(stats["forward"][20])

        # 如果卖出后价格下跌，lower 高 = 有效
        print(f"  {reason:<24s} {stats['count']:>5d} {avg_pnl:>+10,.0f} {avg_pnl_pct:>+7.2f}% {avg_hold:>6.1f}d "
              f"{e5:>8s} {a5:>7s} {e10:>8s} {a10:>7s} {e20:>8s} {a20:>7s}")

    # ── 买入规则 ──
    if buy_stats:
        print(f"\n  ── 买入/回补规则有效性（买入后价格上涨=有效）──")
        print(f"  {'规则':<24s} {'笔数':>5s} "
              f"{'5D有效%':>8s} {'5D均%':>7s} {'10D有效%':>8s} {'10D均%':>7s} {'20D有效%':>8s} {'20D均%':>7s}")
        print(f"  {'─' * 90}")

        for reason in sorted(buy_stats.keys()):
            stats = buy_stats[reason]
            if stats["count"] == 0:
                continue

            def _eff_str(fd):
                if fd["total"] == 0:
                    return "-", "-"
                eff = fd["higher"] / fd["total"] * 100
                return f"{eff:5.1f}%", f"{fd['avg_pct']:+6.2f}%"

            e5, a5 = _eff_str(stats["forward"][5])
            e10, a10 = _eff_str(stats["forward"][10])
            e20, a20 = _eff_str(stats["forward"][20])

            print(f"  {reason:<24s} {stats['count']:>5d} "
                  f"{e5:>8s} {a5:>7s} {e10:>8s} {a10:>7s} {e20:>8s} {a20:>7s}")

    # ── 总结 ──
    print(f"\n  ── 研判建议 ──")
    suggestions = []

    for reason, stats in sell_stats.items():
        if stats["count"] < 3:
            continue
        # 卖出后20日如果 >50% 下跌 → 有效
        fd20 = stats["forward"][20]
        if fd20["total"] > 0:
            eff = fd20["lower"] / fd20["total"] * 100
            if eff >= 60:
                suggestions.append(f"  [KEEP] {reason}: 20日有效性 {eff:.0f}% -> 保留")
            elif eff < 40:
                suggestions.append(f"  [WARN] {reason}: 20日有效性仅 {eff:.0f}% (卖飞率高) -> 考虑放宽条件或取消")
            else:
                suggestions.append(f"  [NEUT] {reason}: 20日有效性 {eff:.0f}% -> 中性, 观察")

    for reason, stats in buy_stats.items():
        if stats["count"] < 3:
            continue
        fd20 = stats["forward"][20]
        if fd20["total"] > 0:
            eff = fd20["higher"] / fd20["total"] * 100
            if eff >= 60:
                suggestions.append(f"  [KEEP] {reason}: 20日有效性 {eff:.0f}% -> 保留")
            elif eff < 40:
                suggestions.append(f"  [WARN] {reason}: 20日有效性仅 {eff:.0f}% -> 考虑取消或调整条件")
            else:
                suggestions.append(f"  [NEUT] {reason}: 20日有效性 {eff:.0f}% -> 中性, 观察")

    for s in suggestions:
        print(s)


# ============================================================
# Excel 导出
# ============================================================
def _export_to_excel(result, closed_trades, open_positions, sell_stats, buy_stats,
                     start_date, end_date):
    output_dir = os.path.join(_PROJECT_ROOT, "reports")
    os.makedirs(output_dir, exist_ok=True)
    filename = f"回测交易记录_box_breakout_position_mgmt_{start_date}_{end_date}_v2.xlsx"
    filepath = os.path.join(output_dir, filename)

    trade_rows = []
    for b, s, matched_shares in closed_trades:
        ret_pct = (s.price - b.price) / b.price * 100 if b.price > 0 else 0
        detail = getattr(b, "reason_detail", None)
        if isinstance(detail, dict):
            ci = detail.get("candle_index", -1)
            reason_str = f"第{ci+1}个{'炸板' if detail.get('is_zhaban') else '涨停'}K线 {detail.get('candle_date','?')}"
            detail_json = json.dumps(detail, ensure_ascii=False)
            raw_buy_reason = "箱体突破"
        else:
            raw_buy_reason = getattr(b, "reason", "") or "箱体突破"
            reason_str = BUY_REASON_MAP_INVERT.get(raw_buy_reason, raw_buy_reason)
            detail_json = ""

        trade_rows.append({
            "股票代码": b.code,
            "买入日期": b.date,
            "买入价": round(b.price, 2),
            "卖出日期": s.date,
            "卖出价": round(s.price, 2),
            "持仓天数": s.hold_days,
            "收益率%": round(ret_pct, 2),
            "盈亏金额": round(s.pnl, 2),
            "买入原因": reason_str,
            "买入原因编码": raw_buy_reason,
            "买入原因详解": detail_json,
            "卖出原因": s.reason,
            "匹配股数": matched_shares,
        })
    df_trades = pd.DataFrame(trade_rows)

    open_rows = []
    for buy_rec, remaining in open_positions:
        open_rows.append({
            "股票代码": buy_rec.code,
            "买入日期": buy_rec.date,
            "买入价": round(buy_rec.price, 2),
            "剩余股数": remaining,
            "买入金额": round(buy_rec.amount, 2),
        })
    df_open = pd.DataFrame(open_rows)

    df_equity = pd.DataFrame(result.daily_equity, columns=["日期", "总资产"])
    df_equity["日期"] = df_equity["日期"].astype(str)
    df_equity["收益率%"] = (df_equity["总资产"] / result.start_cash - 1) * 100
    peak = df_equity["总资产"].cummax()
    df_equity["回撤%"] = ((peak - df_equity["总资产"]) / peak) * 100

    total_closed = len(closed_trades)
    if total_closed > 0:
        total_win = sum(1 for _, s, _ in closed_trades if s.pnl > 0)
        total_loss = sum(1 for _, s, _ in closed_trades if s.pnl <= 0)
        win_rate = total_win / total_closed * 100
        total_pnl_val = sum(s.pnl for _, s, _ in closed_trades)
        pnl_list = [s.pnl for _, s, _ in closed_trades]
        avg_pnl = total_pnl_val / total_closed
        hold_days_all = [s.hold_days for _, s, _ in closed_trades if s.hold_days > 0]
        avg_hold = sum(hold_days_all) / len(hold_days_all) if hold_days_all else 0
    else:
        total_win = total_loss = 0
        win_rate = 0
        total_pnl_val = 0
        pnl_list = [0]
        avg_pnl = 0
        avg_hold = 0
        hold_days_all = [0]

    summary_data = {
        "指标": [
            "回测区间", "策略名称", "卖出模式", "初始资金", "期末总资产", "总收益率",
            "年化收益率", "最大回撤", "回撤天数",
            "总交易次数(已平仓)", "未平仓数", "盈利次数", "亏损次数", "胜率",
            "总盈亏(元)", "总手续费(元)", "平均每笔盈亏(元)",
            "最大单笔盈利(元)", "最大单笔亏损(元)",
            "平均持仓(天)", "最短持仓(天)", "最长持仓(天)",
        ],
        "数值": [
            f"{start_date} ~ {end_date}", "箱体突破 + 分层仓位管理", "分层仓位管理(利润+K线+MA5/20)",
            f"{result.start_cash:,.0f}", f"{result.end_value:,.2f}",
            f"{result.total_return_pct:.2f}%", f"{result.annual_return_pct:.2f}%",
            f"{result.max_drawdown_pct:.2f}%", str(result.max_drawdown_days),
            str(total_closed), str(len(open_positions)),
            str(total_win), str(total_loss), f"{win_rate:.1f}%",
            f"{total_pnl_val:+,.0f}", f"{result.total_commission:,.0f}",
            f"{avg_pnl:+,.0f}",
            f"{max(pnl_list):+,.0f}" if pnl_list else "0",
            f"{min(pnl_list):+,.0f}" if pnl_list else "0",
            f"{avg_hold:.1f}",
            str(min(hold_days_all)) if hold_days_all else "0",
            str(max(hold_days_all)) if hold_days_all else "0",
        ],
    }
    df_summary = pd.DataFrame(summary_data)

    monthly = defaultdict(lambda: {"交易笔数": 0, "盈亏合计": 0.0})
    for b, s, _ in closed_trades:
        m = b.date[:7]
        monthly[m]["交易笔数"] += 1
        monthly[m]["盈亏合计"] += s.pnl
    monthly_rows = [{"月份": m, "交易笔数": s["交易笔数"], "盈亏合计": round(s["盈亏合计"], 2)}
                    for m, s in sorted(monthly.items())]
    df_monthly = pd.DataFrame(monthly_rows)

    reason_stats = defaultdict(lambda: {"笔数": 0, "盈亏合计": 0.0, "持仓合计": 0, "盈利笔数": 0})
    for _, s, _ in closed_trades:
        reason_stats[s.reason]["笔数"] += 1
        reason_stats[s.reason]["盈亏合计"] += s.pnl
        reason_stats[s.reason]["持仓合计"] += s.hold_days
        if s.pnl > 0:
            reason_stats[s.reason]["盈利笔数"] += 1
    reason_rows = []
    for reason, stats in sorted(reason_stats.items(), key=lambda x: -x[1]["笔数"]):
        avg_h = stats["持仓合计"] / stats["笔数"] if stats["笔数"] > 0 else 0
        wr = stats["盈利笔数"] / stats["笔数"] * 100 if stats["笔数"] > 0 else 0
        reason_rows.append({
            "卖出原因": reason, "笔数": stats["笔数"],
            "盈亏合计": round(stats["盈亏合计"], 2),
            "平均持仓天": round(avg_h, 1), "胜率%": round(wr, 1),
        })
    df_reason = pd.DataFrame(reason_rows)

    # ── 规则有效性 sheet ──
    eff_rows = []
    FORWARD_DAYS = [5, 10, 20]
    for reason, stats in sorted(sell_stats.items()):
        if stats["count"] == 0:
            continue
        row = {"类型": "卖出", "规则": reason, "笔数": stats["count"],
               "总盈亏": round(stats["total_pnl"], 2)}
        for d in FORWARD_DAYS:
            fd = stats["forward"][d]
            if fd["total"] > 0:
                eff = fd["lower"] / fd["total"] * 100
                row[f"{d}日有效性%"] = round(eff, 1)
                row[f"{d}日均收益%"] = round(fd["avg_pct"], 2)
            else:
                row[f"{d}日有效性%"] = "-"
                row[f"{d}日均收益%"] = "-"
        eff_rows.append(row)

    for reason, stats in sorted(buy_stats.items()):
        if stats["count"] == 0:
            continue
        row = {"类型": "买入", "规则": reason, "笔数": stats["count"],
               "总盈亏": 0}
        for d in FORWARD_DAYS:
            fd = stats["forward"][d]
            if fd["total"] > 0:
                eff = fd["higher"] / fd["total"] * 100
                row[f"{d}日有效性%"] = round(eff, 1)
                row[f"{d}日均收益%"] = round(fd["avg_pct"], 2)
            else:
                row[f"{d}日有效性%"] = "-"
                row[f"{d}日均收益%"] = "-"
        eff_rows.append(row)
    df_effectiveness = pd.DataFrame(eff_rows)

    # ── 所有原始交易记录 ──
    raw_rows = []
    for t in result.trades:
        raw_rows.append({
            "日期": t.date, "代码": t.code, "方向": t.action,
            "价格": round(t.price, 2), "股数": t.shares,
            "金额": round(t.amount, 2), "佣金": round(t.commission, 2),
            "原因": t.reason, "盈亏": round(t.pnl, 2) if t.pnl else 0,
            "持仓天数": t.hold_days if hasattr(t, "hold_days") and t.hold_days else "",
        })
    df_raw = pd.DataFrame(raw_rows)

    with pd.ExcelWriter(filepath, engine="openpyxl") as writer:
        df_trades.to_excel(writer, sheet_name="交易明细", index=False)
        if not df_open.empty:
            df_open.to_excel(writer, sheet_name="未平仓", index=False)
        df_equity.to_excel(writer, sheet_name="每日净值", index=False)
        df_summary.to_excel(writer, sheet_name="汇总统计", index=False)
        df_monthly.to_excel(writer, sheet_name="月度分布", index=False)
        df_reason.to_excel(writer, sheet_name="卖出原因", index=False)
        df_effectiveness.to_excel(writer, sheet_name="规则有效性", index=False)
        df_raw.to_excel(writer, sheet_name="原始交易记录", index=False)

    print(f"\nExcel 已导出: {filepath}")
    return filepath


def main():
    # ============================================================
    # 回测参数
    # ============================================================
    START_DATE = "2024-09-01"
    END_DATE = "2026-04-30"
    POOL_TAGS = ["核心", "新兴", "趋势"]
    INITIAL_CASH = 1_000_000
    COMMISSION = 0.00075
    MAX_PER_STOCK = 0.1
    N_JOBS = 10

    print("=" * 60)
    print("涨停箱体突破 + 分层仓位管理 — 2024.09-2026.04 回测")
    print("=" * 60)
    print(f"回测区间: {START_DATE} → {END_DATE}")
    print(f"初始资金: {INITIAL_CASH:,.0f}")
    print(f"手续费率: {COMMISSION:.4f} ({COMMISSION*2*100:.2f}% 双边)")
    print(f"单票上限: {MAX_PER_STOCK*100:.0f}%")
    print(f"卖出模式: 分层仓位管理")
    print(f"  - 利润达标: +10%/+20%/+30% 各减10%")
    print(f"  - K线风险:   长上影线/大阴包阳(互斥) 减30%")
    print(f"  - MA5破位:   减30%(支持回补)")
    print(f"  - MA20收复:  加仓10%/40%(支持回补)")
    print(f"  - MA20清仓:  减剩余")
    print(f"并行进程: {N_JOBS}")
    print()

    # ============================================================
    # 1. 连接数据库 + 加载板块池
    # ============================================================
    print("=" * 60)
    print("1. 初始化数据库连接 + 加载核心池")
    print("=" * 60)

    cfg = load_sqlserver_config()
    db = DBHelper(cfg["host"], cfg["database"], cfg["user"], cfg["password"])

    pool = BlockPoolSelector(db_helper=db)
    date = pd.Timestamp(START_DATE)
    pools = pool.identify_pools(date, debug=True)

    target_blocks = [c for c, t in pools.items() if t in POOL_TAGS]
    print(f"核心池板块数: {len(target_blocks)}")

    # ============================================================
    # 2. 初始化策略 & 引擎
    # ============================================================
    print(f"\n{'=' * 60}")
    print("2. 初始化策略 & 引擎")
    print("=" * 60)

    strategy = BoxBreakoutPositionStrategy()
    print(f"  策略: {strategy.name}")
    print(f"  参数: {strategy.params}")

    engine = BacktestEngine(verbose=True, n_jobs=N_JOBS)
    engine.set_block_pool(pool, tags=POOL_TAGS)
    engine.set_strategy(strategy)
    engine.set_cash(INITIAL_CASH)
    engine.set_commission(COMMISSION)
    engine.set_max_per_stock(MAX_PER_STOCK)
    engine.set_position_mgmt(True)   # 启用分层仓位管理
    engine.set_date_range(START_DATE, END_DATE)

    # ============================================================
    # 3. 运行回测
    # ============================================================
    print(f"\n{'=' * 60}")
    print(f"3. 运行回测: {START_DATE} → {END_DATE}")
    print("=" * 60)

    result = engine.run()

    # ============================================================
    # 4. 配对买卖 → 完整交易记录（支持部分平仓）
    # ============================================================
    closed_trades, open_positions = _pair_trades_with_partial_fills(result.trades)
    print(f"\n交易配对: {len(closed_trades)} 笔已平仓, {len(open_positions)} 笔未平仓")

    # ============================================================
    # 5. 规则有效性分析
    # ============================================================
    sell_stats, buy_stats = _analyze_rule_effectiveness(
        closed_trades, result.trades, engine.data
    )

    # ============================================================
    # 6. 统计汇总
    # ============================================================
    print(f"\n{'=' * 120}")
    print("6. 回测结果统计")
    print("=" * 120)

    total_win = sum(1 for _, s, _ in closed_trades if s.pnl > 0)
    total_loss = sum(1 for _, s, _ in closed_trades if s.pnl <= 0)
    total_closed = len(closed_trades)
    total_pnl = sum(s.pnl for _, s, _ in closed_trades)
    total_commission = sum(t.commission for t in result.trades)

    if total_closed > 0:
        win_rate = total_win / total_closed * 100

        hold_days_list = [s.hold_days for _, s, _ in closed_trades if s.hold_days > 0]
        avg_hold = sum(hold_days_list) / len(hold_days_list) if hold_days_list else 0
        max_hold = max(hold_days_list) if hold_days_list else 0
        min_hold = min(hold_days_list) if hold_days_list else 0

        pnl_list = [s.pnl for _, s, _ in closed_trades]
        max_win = max(pnl_list)
        max_loss = min(pnl_list)

        print(f"\n  ── 交易统计 ──")
        print(f"  总交易次数:     {total_closed}")
        print(f"  盈利次数:       {total_win}")
        print(f"  亏损次数:       {total_loss}")
        print(f"  胜率:           {win_rate:.1f}%")
        print(f"  未平仓:         {len(open_positions)}")

        print(f"\n  ── 收益统计 ──")
        print(f"  总盈亏:         {total_pnl:+,.0f} 元")
        print(f"  总手续费:       {total_commission:,.0f} 元")
        print(f"  最大单笔盈利:   {max_win:+,.0f} 元")
        print(f"  最大单笔亏损:   {max_loss:+,.0f} 元")
        print(f"  平均每笔盈亏:   {total_pnl/total_closed:+,.0f} 元")

        print(f"\n  ── 持仓分析 ──")
        print(f"  平均持仓天数:   {avg_hold:.1f} 天")
        print(f"  最短持仓:       {min_hold} 天")
        print(f"  最长持仓:       {max_hold} 天")

        # 按卖出原因统计
        print(f"\n  ── 卖出原因分布 ──")
        reason_stats = defaultdict(lambda: {"count": 0, "pnl": 0.0, "hold_days": []})
        for _, s, _ in closed_trades:
            reason_stats[s.reason]["count"] += 1
            reason_stats[s.reason]["pnl"] += s.pnl
            reason_stats[s.reason]["hold_days"].append(s.hold_days)

        for reason, stats in sorted(reason_stats.items(), key=lambda x: -x[1]["count"]):
            avg_h = sum(stats["hold_days"]) / len(stats["hold_days"])
            wr = sum(1 for h in stats["hold_days"] if h > 0)  # 简单计数
            print(f"    {reason}: {stats['count']}笔, "
                  f"盈亏合计 {stats['pnl']:+,.0f}元, "
                  f"平均持仓 {avg_h:.0f}天")

        # 月度分布
        print(f"\n  ── 月度交易分布 ──")
        monthly = defaultdict(lambda: {"buy": 0, "sell": 0, "pnl": 0.0})
        for b, s, _ in closed_trades:
            m = b.date[:7]
            monthly[m]["buy"] += 1
            monthly[m]["sell"] += 1
            monthly[m]["pnl"] += s.pnl

        for m in sorted(monthly.keys()):
            st = monthly[m]
            print(f"    {m}: 交易{st['buy']}笔, 盈亏{st['pnl']:+,.0f}元")

        # 按买入原因统计
        print(f"\n  ── 买入信号分布（按涨停K线索引）──")
        candle_stats = defaultdict(lambda: {"count": 0, "pnl": 0.0, "hold_days": []})
        for b, s, _ in closed_trades:
            detail = getattr(b, "reason_detail", None)
            ci = detail.get("candle_index", -1) if isinstance(detail, dict) else -1
            key = f"第{ci+1}个涨停K线" if ci >= 0 else "未知"
            candle_stats[key]["count"] += 1
            candle_stats[key]["pnl"] += s.pnl
            candle_stats[key]["hold_days"].append(s.hold_days)

        for key, stats in sorted(candle_stats.items()):
            avg_h = sum(stats["hold_days"]) / len(stats["hold_days"])
            print(f"    {key}: {stats['count']}笔, "
                  f"盈亏合计 {stats['pnl']:+,.0f}元, "
                  f"平均持仓 {avg_h:.0f}天")

    else:
        print("\n  无已平仓交易")

    # ============================================================
    # 7. 引擎自带摘要
    # ============================================================
    print(result)

    # ============================================================
    # 8. 规则有效性分析
    # ============================================================
    _print_rule_effectiveness(sell_stats, buy_stats)

    # ============================================================
    # 9. 交易明细（前30笔 + 后30笔）
    # ============================================================
    print(f"\n{'=' * 140}")
    print("9. 交易明细（前30笔 + 后30笔）")
    print("=" * 140)

    show_trades = closed_trades[:30] + closed_trades[-30:] if len(closed_trades) > 60 else closed_trades
    if len(closed_trades) > 60:
        print(f"  ... 中间省略 {len(closed_trades) - 60} 笔 ...\n")

    for bi, (b, s, matched_shares) in enumerate(show_trades):
        ret_pct = (s.price - b.price) / b.price * 100
        idx = bi + 1 if bi < 30 else len(closed_trades) - (len(show_trades) - bi) + 1

        detail = getattr(b, "reason_detail", None)
        if isinstance(detail, dict):
            ci = detail.get("candle_index", -1)
            cd = detail.get("candle_date", "?")
            is_zb = "炸板" if detail.get("is_zhaban") else "涨停"
            box_info = f"{detail.get('box_bottom_date', '?')}~{detail.get('box_top_date', '?')}"
            reason_extra = f"第{ci+1}个{is_zb}K线({cd}) 箱体[{box_info}]"
        else:
            reason_extra = str(detail) if detail else ""

        print(
            f"  #{idx:<4d} {b.code}  "
            f"买 {b.date} @{b.price:>8.2f} → "
            f"卖 {s.date} @{s.price:>8.2f}  │  "
            f"持仓{s.hold_days:>3d}天  │  "
            f"收益{ret_pct:>+7.2f}%  │  "
            f"盈亏{s.pnl:>+10,.0f}元  │  "
            f"{s.reason}  │  "
            f"{reason_extra}  │  "
            f"匹配{matched_shares}股"
        )

    print(f"\n全量回测完成。")

    # ============================================================
    # 10. 导出 Excel
    # ============================================================
    excel_path = _export_to_excel(
        result, closed_trades, open_positions, sell_stats, buy_stats,
        START_DATE, END_DATE
    )

    # ============================================================
    # 11. 自动导出 KLine-Web 数据
    # ============================================================
    print(f"\n{'=' * 60}")
    print("11. 导出 KLine-Web 数据")
    print("=" * 60)
    export_script = os.path.join(
        _PROJECT_ROOT, "bt_framework", "examples", "export_backtest_for_kline.py"
    )
    import subprocess
    subprocess.run(
        [sys.executable, export_script, excel_path],
        cwd=_PROJECT_ROOT,
    )

    # ============================================================
    # 12. 发送企业微信通知
    # ============================================================
    print(f"\n{'=' * 60}")
    print("12. 发送企业微信通知")
    print("=" * 60)
    _send_wechat_notification(
        result, closed_trades, open_positions, sell_stats, buy_stats,
        START_DATE, END_DATE, excel_path
    )


# ── 企业微信通知 ──
WECHAT_WEBHOOK = "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=bacf55e7-0cbc-4c5f-b6db-d0b07465784f"


def _send_wechat_notification(result, closed_trades, open_positions, sell_stats, buy_stats,
                              start_date, end_date, excel_path):
    """发送回测结果摘要到企业微信"""
    total_closed = len(closed_trades)
    if total_closed == 0:
        return

    total_win = sum(1 for _, s, _ in closed_trades if s.pnl > 0)
    win_rate = total_win / total_closed * 100
    total_pnl = sum(s.pnl for _, s, _ in closed_trades)

    # 卖出原因 Top 5
    reason_lines = []
    reason_totals = defaultdict(lambda: {"count": 0, "pnl": 0.0})
    for _, s, _ in closed_trades:
        reason_totals[s.reason]["count"] += 1
        reason_totals[s.reason]["pnl"] += s.pnl
    for reason, st in sorted(reason_totals.items(), key=lambda x: -x[1]["count"])[:6]:
        emoji = "🟢" if st["pnl"] > 0 else "🔴"
        reason_lines.append(
            f"> {emoji} {reason}: **{st['count']}**笔, 盈亏{st['pnl']:+,.0f}元"
        )

    # 规则有效性 Top 发现
    effectiveness_notes = []
    if sell_stats:
        for rule, st in sorted(sell_stats.items(), key=lambda x: -(x[1].get("eff_20d", 0) or 0)):
            eff = st.get("eff_20d", 0) or 0
            avg_ret = st.get("avg_return_20d", 0) or 0
            cnt = st.get("count", 0)
            if cnt >= 10:
                tag = "✅" if eff > 55 else ("⚠️" if eff > 45 else "❌")
                effectiveness_notes.append(
                    f"> {tag} {rule}: {eff:.1f}%有效, 20日均收益{avg_ret:+.1f}%"
                )
        effectiveness_notes = effectiveness_notes[:6]

    markdown = f"""# 📊 分层仓位管理回测完成

> 区间: **{start_date} ~ {end_date}**
> 时间: {datetime.now().strftime('%Y-%m-%d %H:%M')}

## 核心指标
> 初始资金: **{result.start_cash:,.0f}** 元
> 期末总资产: **{result.end_value:,.0f}** 元
> 总收益率: **<font color="{'info' if result.total_return_pct > 0 else 'warning'}">{result.total_return_pct:+.1f}%</font>**
> 年化收益率: **{result.annual_return_pct:+.1f}%**
> 最大回撤: **{result.max_drawdown_pct:.1f}%** ({result.max_drawdown_days}天)
> 胜率: **{win_rate:.1f}%** ({total_win}赢/{total_closed - total_win}亏)
> 总盈亏: **{total_pnl:+,.0f}** 元
> 手续费: **{result.total_commission:,.0f}** 元
> 已平仓: **{total_closed}** 笔 / 未平仓: **{len(open_positions)}** 笔

## 卖出原因分布
{chr(10).join(reason_lines) if reason_lines else '> 无数据'}

## 规则有效性 (20日前向)
{chr(10).join(effectiveness_notes) if effectiveness_notes else '> 无数据'}

## 文件
> Excel: `{os.path.basename(excel_path)}`
> KLine-Web: http://127.0.0.1:8080
"""

    try:
        resp = requests.post(
            WECHAT_WEBHOOK,
            json={"msgtype": "markdown", "markdown": {"content": markdown}},
            timeout=10,
        )
        rj = resp.json()
        if rj.get("errcode") == 0:
            print("\n[OK] 企业微信通知已发送")
        else:
            print(f"\n[WARN] 企业微信发送失败: {rj.get('errmsg', resp.text)}")
    except Exception as e:
        print(f"\n[WARN] 企业微信通知异常: {e}")


if __name__ == '__main__':
    main()

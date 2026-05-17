# -*- coding: utf-8 -*-
"""
MA5金叉MA20 + MA60斜率向上 策略回测。

对比两种场景：
  策略A — MA5/MA20 在 MA60 之上金叉（多头结构）
  策略B — MA5/MA20 在 MA60 之下金叉（超跌反弹）

用法：
    cd c:/tool/RPS市场分析系统
    python bt_framework/examples/run_ma5_cross_ma20.py
"""

import os
import sys
import time

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _PROJECT_ROOT)

from collections import defaultdict
from datetime import datetime

import pandas as pd

from bt_framework.engine import BacktestEngine
from bt_framework.block_pool import BlockPoolSelector
from bt_framework.examples.strategies.MA5金叉MA20_MA60斜率向上策略 import MA5CrossMA20_MA60SlopeStrategy

# ============================================================
# 配置
# ============================================================
TEST_DATE = "2025-01-02"
END_DATE = "2026-04-29"
POOL_TAGS = ["核心", "新兴", "趋势"]
CASH = 1_000_000
MAX_PER_STOCK = 0.10
TIMESTAMP = datetime.now().strftime("%Y%m%d_%H%M%S")
EXCEL_OUT = os.path.join(
    _PROJECT_ROOT, "reports",
    f"回测交易记录_ma5_cross_ma20_{TIMESTAMP}.xlsx"
)
LOG_FILE = os.path.join(
    _PROJECT_ROOT, "reports",
    f"回测进度_ma5_cross_ma20_{TIMESTAMP}.log"
)


def timestamp(label=""):
    """打印带时间戳的日志"""
    ts = datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] {label}")


def run_one(name, zone, pool):
    """运行一次回测，返回 (result, closed_trades, open_positions, timings)"""
    print(f"\n{'=' * 70}")
    print(f"  {name}: zone={zone}")
    print(f"{'=' * 70}")

    strategy = MA5CrossMA20_MA60SlopeStrategy(zone=zone)
    engine = BacktestEngine(verbose=True, n_jobs=10, log_file=LOG_FILE)
    engine.set_block_pool(pool, tags=POOL_TAGS)
    engine.set_strategy(strategy)
    engine.set_cash(CASH)
    engine.set_commission(0.001)
    engine.set_max_per_stock(MAX_PER_STOCK)
    engine.set_stop_loss(0.10)
    engine.set_date_range(TEST_DATE, END_DATE)

    t0 = time.time()
    result = engine.run()
    elapsed = time.time() - t0

    # 配对买卖
    buy_map = {}
    closed_trades = []
    open_positions = []
    for t in result.trades:
        if t.action == "buy":
            buy_map.setdefault(t.code, []).append(t)
        elif t.action == "sell":
            if t.code in buy_map and buy_map[t.code]:
                closed_trades.append((buy_map[t.code].pop(0), t))
    for buys in buy_map.values():
        for b in buys:
            open_positions.append(b)

    return result, closed_trades, open_positions, elapsed


def print_summary(name, result, closed_trades, open_positions, elapsed):
    """打印汇总"""
    total = len(closed_trades)
    if total == 0:
        print(f"\n  {name}: 无交易")
        return

    wins = sum(1 for _, s in closed_trades if s.pnl > 0)
    losses = total - wins
    total_pnl = sum(s.pnl for _, s in closed_trades)

    hold_days = [s.hold_days for _, s in closed_trades]

    # 按理由分布
    reason_pnl = defaultdict(lambda: {"count": 0, "pnl": 0.0})
    for _, s in closed_trades:
        r = s.reason
        reason_pnl[r]["count"] += 1
        reason_pnl[r]["pnl"] += s.pnl

    # 盈亏分布
    rets = [(s.price - b.price) / b.price * 100 for b, s in closed_trades]

    print(f"\n  ── {name} ──")
    print(f"  耗时: {elapsed:.1f}s")
    print(f"  交易: {total}笔  |  盈{wins}/亏{losses}  |  胜率 {wins/total*100:.1f}%")
    print(f"  盈亏: {total_pnl:+,.0f}元")
    print(f"  持仓: 平均{sum(hold_days)/len(hold_days):.0f}天  |  最短{min(hold_days)}天  |  最长{max(hold_days)}天")
    print(f"  收益率: 平均{sum(rets)/len(rets):+.2f}%  |  最佳{max(rets):+.2f}%  |  最差{min(rets):+.2f}%")
    print(f"  未平仓: {len(open_positions)}笔")

    print(f"\n  卖出原因:")
    for reason, stats in sorted(reason_pnl.items(), key=lambda x: -x[1]["count"]):
        print(f"    {reason}: {stats['count']}笔, 盈亏{stats['pnl']:+,.0f}元")

    # 最近10笔
    print(f"\n  最近10笔交易:")
    for b, s in closed_trades[-10:]:
        ret = (s.price - b.price) / b.price * 100
        print(f"    {b.code} 买{b.date} @{b.price:.2f} → 卖{s.date} @{s.price:.2f}  持{s.hold_days}天  {ret:+.2f}%  因:{s.reason}")

    print(f"\n{result}")


def build_trade_df(trades, strategy_label):
    """将买卖配对转为 DataFrame"""
    rows = []
    for b, s in trades:
        ret_pct = (s.price - b.price) / b.price * 100
        rows.append({
            "策略": strategy_label,
            "代码": b.code,
            "买入日期": b.date,
            "买入价": round(b.price, 2),
            "卖出日期": s.date,
            "卖出价": round(s.price, 2),
            "持仓天数": s.hold_days,
            "收益率%": round(ret_pct, 2),
            "盈亏金额": round(s.pnl, 2),
            "卖出原因": s.reason,
        })
    return pd.DataFrame(rows)


# ============================================================
# 主流程
# ============================================================
if __name__ == "__main__":
    t_start = time.time()

    print("=" * 70)
    print(f"  MA5金叉MA20 + MA60斜率向上 — 双场景对比回测")
    print(f"  日期: {TEST_DATE} → {END_DATE}")
    print(f"  板块: {', '.join(POOL_TAGS)}")
    print(f"  进程: 10")
    print(f"  日志: {LOG_FILE}")
    print("=" * 70)

    # 初始化日志文件
    with open(LOG_FILE, "w", encoding="utf-8") as f:
        f.write(f"MA5金叉MA20 + MA60斜率向上 双场景回测\n")
        f.write(f"日期: {TEST_DATE} → {END_DATE}\n")
        f.write(f"板块: {', '.join(POOL_TAGS)}\n")
        f.write(f"进程: 10\n")
        f.write(f"开始: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write(f"{'=' * 60}\n")

    # ---- 加载板块池 ----
    timestamp("开始加载板块池...")
    pool = BlockPoolSelector()
    date = pd.Timestamp(TEST_DATE)
    pools = pool.identify_pools(date, debug=False)
    all_blocks = [c for c, t in pools.items() if t in POOL_TAGS]

    all_stocks = set()
    for d in pool.get_all_dates():
        if d < date or d > pd.Timestamp(END_DATE):
            continue
        all_stocks.update(pool.get_pool_stocks(d, POOL_TAGS))
    print(f"  板块: {len(all_blocks)}个, 候选股票: {len(all_stocks)}只")
    timestamp("板块池加载完成")

    # ---- 场景A ----
    timestamp("开始 策略A（上方金叉）...")
    res_a, trades_a, open_a, t_a = run_one("策略A（上方金叉）", "above", pool)
    timestamp(f"策略A 完成 (引擎耗时 {t_a:.1f}s)")
    print_summary("策略A（上方金叉）", res_a, trades_a, open_a, t_a)

    # ---- 场景B ----
    timestamp("开始 策略B（下方金叉）...")
    res_b, trades_b, open_b, t_b = run_one("策略B（下方金叉）", "below", pool)
    timestamp(f"策略B 完成 (引擎耗时 {t_b:.1f}s)")
    print_summary("策略B（下方金叉）", res_b, trades_b, open_b, t_b)

    # ---- 对比 ----
    print(f"\n{'=' * 70}")
    print("  双场景对比")
    print(f"{'=' * 70}")
    print(f"  {'场景':<20} {'笔数':>5} {'胜率':>6} {'总盈亏':>12} {'平均持仓':>8} {'平均收益':>8} {'年化':>8} {'最大回撤':>8}")
    print(f"  {'─' * 70}")
    for label, res, trades in [
        ("策略A（上方金叉）", res_a, trades_a),
        ("策略B（下方金叉）", res_b, trades_b),
    ]:
        if not trades:
            print(f"  {label:<20} {'无交易':>5}")
            continue
        n = len(trades)
        w = sum(1 for _, s in trades if s.pnl > 0)
        tp = sum(s.pnl for _, s in trades)
        days = [s.hold_days for _, s in trades]
        rets = [(s.price - b.price) / b.price * 100 for b, s in trades]
        print(f"  {label:<20} {n:>5} {w/n*100:>5.1f}% {tp:>+11.0f}元 {sum(days)/len(days):>7.0f}天 {sum(rets)/len(rets):>+7.2f}% {res.annual_return_pct:>7.1f}% {res.max_drawdown_pct:>7.1f}%")

    # ---- 导出 Excel ----
    timestamp("导出 Excel...")
    dfs = []
    if trades_a:
        dfs.append(build_trade_df(trades_a, "策略A-上方金叉"))
    if trades_b:
        dfs.append(build_trade_df(trades_b, "策略B-下方金叉"))

    if dfs:
        all_df = pd.concat(dfs, ignore_index=True)

        with pd.ExcelWriter(EXCEL_OUT, engine="openpyxl") as writer:
            # Sheet1: 全部交易明细
            all_df.to_excel(writer, sheet_name="交易明细", index=False)

            # Sheet2: 策略汇总对比
            summary_rows = []
            for label, res, trades in [
                ("策略A-上方金叉", res_a, trades_a),
                ("策略B-下方金叉", res_b, trades_b),
            ]:
                if not trades:
                    summary_rows.append({"策略": label, "笔数": 0})
                    continue
                n = len(trades)
                w = sum(1 for _, s in trades if s.pnl > 0)
                tp = sum(s.pnl for _, s in trades)
                days = [s.hold_days for _, s in trades]
                rets = [(s.price - b.price) / b.price * 100 for b, s in trades]
                summary_rows.append({
                    "策略": label,
                    "笔数": n,
                    "盈利笔数": w,
                    "亏损笔数": n - w,
                    "胜率%": round(w / n * 100, 1),
                    "总盈亏元": round(tp, 2),
                    "平均持仓天": round(sum(days) / len(days), 1),
                    "平均收益率%": round(sum(rets) / len(rets), 2),
                    "最大盈利%": round(max(rets), 2),
                    "最大亏损%": round(min(rets), 2),
                    "年化收益率%": res.annual_return_pct,
                    "最大回撤%": res.max_drawdown_pct,
                    "期末资产": res.end_value,
                })
            summary_df = pd.DataFrame(summary_rows)
            summary_df.to_excel(writer, sheet_name="策略汇总", index=False)

            # Sheet3: 按股票汇总
            if not all_df.empty:
                stock_summary = all_df.groupby(["策略", "代码"]).agg(
                    交易次数=("收益率%", "count"),
                    平均收益率=("收益率%", "mean"),
                    总盈亏=("盈亏金额", "sum"),
                    平均持仓天=("持仓天数", "mean"),
                ).reset_index()
                stock_summary["平均收益率"] = stock_summary["平均收益率"].round(2)
                stock_summary["总盈亏"] = stock_summary["总盈亏"].round(2)
                stock_summary["平均持仓天"] = stock_summary["平均持仓天"].round(1)
                stock_summary.to_excel(writer, sheet_name="按股票汇总", index=False)

        print(f"  已导出: {EXCEL_OUT}")
    else:
        print("  无交易记录，跳过导出")

    total_elapsed = time.time() - t_start
    timestamp(f"全部完成！总耗时 {total_elapsed:.1f}s ({total_elapsed/60:.1f}分钟)")

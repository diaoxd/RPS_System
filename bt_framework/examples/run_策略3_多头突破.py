# -*- coding: utf-8 -*-
"""
策略3 回测入口：多头排列 + 涨停基因 + 让利止盈。

调用策略:
    BullishBreakoutBoxStrategy (多头突破涨停箱体策略.py)

买入条件 (4个全部满足才买入):
    1. MA60趋势确立 — MA60连续3天逐日上升 + 3日斜率>0 + MA20加速快于MA60
    2. 均线多头排列 — MA20>MA60, MA5>MA60, MA5的2日斜率>0, MA60的3日斜率>0
    3. 收盘站上MA5（两种情况任一）：
       a) Close上穿MA5 — 昨收≤MA5，今收>MA5
       b) 盘中探MA5拉回 — 最低<MA5，收盘>MA5
    4. 涨停/炸板基因 — 前30天内有涨停或炸板，且连续涨停≤3个

卖出条件:
    - 收盘价下穿让利修正日线(prot_adj) → 唯一策略卖出
    - 亏损达10% → 强制硬止损（引擎层）
    - 注意: Close下穿MA5 不单独触发卖出

股票池:
    - 板块: 核心 + 趋势（不含新兴）
    - 候选: 近15天内曾入池的股票均可买（不限于当天）

用法:
    cd c:/tool/RPS市场分析系统
    python bt_framework/examples/run_策略3_多头突破.py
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
from bt_framework.examples.strategies.多头突破涨停箱体策略 import BullishBreakoutBoxStrategy

# ============================================================
# 配置
# ============================================================
TEST_DATE = "2025-01-02"
END_DATE = "2026-04-29"
POOL_TAGS = ["核心", "趋势"]          # 不含新兴（噪声大）
POOL_LOOKBACK = 15                    # 近15天入池的股票均可买
CASH = 1_000_000
MAX_PER_STOCK = 0.10

TIMESTAMP = datetime.now().strftime("%Y%m%d_%H%M%S")
EXCEL_OUT = os.path.join(
    _PROJECT_ROOT, "reports",
    f"回测交易记录_策略3_多头突破_{TIMESTAMP}.xlsx"
)
LOG_FILE = os.path.join(
    _PROJECT_ROOT, "reports",
    f"回测进度_策略3_多头突破_{TIMESTAMP}.log"
)


def timestamp(label=""):
    ts = datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] {label}")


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
    print(f"  策略3：多头排列 + 涨停基因 + 让利止盈 回测")
    print(f"  日期: {TEST_DATE} → {END_DATE}")
    print(f"  板块: {', '.join(POOL_TAGS)}  (候选池回溯{POOL_LOOKBACK}天)")
    print(f"  进程: 10")
    print(f"  日志: {LOG_FILE}")
    print("=" * 70)

    with open(LOG_FILE, "w", encoding="utf-8") as f:
        f.write(f"策略3：多头排列+涨停基因+让利止盈 回测\n")
        f.write(f"日期: {TEST_DATE} → {END_DATE}\n")
        f.write(f"板块: {', '.join(POOL_TAGS)}  (候选池回溯{POOL_LOOKBACK}天)\n")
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

    # ---- 策略3 ----
    timestamp("开始 策略3（多头排列+涨停基因+让利止盈）...")

    strategy = BullishBreakoutBoxStrategy(limit_up_lookback=30)
    engine = BacktestEngine(verbose=True, n_jobs=10, log_file=LOG_FILE)
    engine.set_block_pool(pool, tags=POOL_TAGS, lookback_days=POOL_LOOKBACK)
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

    timestamp(f"策略3 完成 (引擎耗时 {elapsed:.1f}s)")

    # ---- 汇总 ----
    total = len(closed_trades)
    if total > 0:
        wins = sum(1 for _, s in closed_trades if s.pnl > 0)
        total_pnl = sum(s.pnl for _, s in closed_trades)
        hold_days = [s.hold_days for _, s in closed_trades]
        rets = [(s.price - b.price) / b.price * 100 for b, s in closed_trades]

        # 按卖出原因分布
        reason_pnl = defaultdict(lambda: {"count": 0, "pnl": 0.0})
        for _, s in closed_trades:
            r = s.reason
            reason_pnl[r]["count"] += 1
            reason_pnl[r]["pnl"] += s.pnl

        print(f"\n  ── 策略3（多头排列+涨停基因+让利止盈）──")
        print(f"  耗时: {elapsed:.1f}s")
        print(f"  交易: {total}笔  |  盈{wins}/亏{total-wins}  |  胜率 {wins/total*100:.1f}%")
        print(f"  盈亏: {total_pnl:+,.0f}元")
        print(f"  持仓: 平均{sum(hold_days)/len(hold_days):.0f}天  |  最短{min(hold_days)}天  |  最长{max(hold_days)}天")
        print(f"  收益率: 平均{sum(rets)/len(rets):+.2f}%  |  最佳{max(rets):+.2f}%  |  最差{min(rets):+.2f}%")
        print(f"  未平仓: {len(open_positions)}笔")

        print(f"\n  卖出原因分布:")
        for reason, stats in sorted(reason_pnl.items(), key=lambda x: -x[1]["count"]):
            print(f"    {reason}: {stats['count']}笔, 盈亏{stats['pnl']:+,.0f}元")

        print(f"\n  最近10笔交易:")
        for b, s in closed_trades[-10:]:
            ret = (s.price - b.price) / b.price * 100
            print(f"    {b.code} 买{b.date} @{b.price:.2f} → 卖{s.date} @{s.price:.2f}  持{s.hold_days}天  {ret:+.2f}%  因:{s.reason}")

        print(f"\n{result}")
    else:
        print(f"\n  策略3: 无交易")

    # ---- 导出 Excel ----
    timestamp("导出 Excel...")
    if closed_trades:
        trade_df = build_trade_df(closed_trades, "策略3-多头突破")

        with pd.ExcelWriter(EXCEL_OUT, engine="openpyxl") as writer:
            trade_df.to_excel(writer, sheet_name="交易明细", index=False)

            # 策略汇总
            n = len(closed_trades)
            w = sum(1 for _, s in closed_trades if s.pnl > 0)
            tp = sum(s.pnl for _, s in closed_trades)
            days = [s.hold_days for _, s in closed_trades]
            rets = [(s.price - b.price) / b.price * 100 for b, s in closed_trades]
            summary_df = pd.DataFrame([{
                "策略": "策略3-多头突破",
                "笔数": n,
                "盈利笔数": w,
                "亏损笔数": n - w,
                "胜率%": round(w / n * 100, 1),
                "总盈亏元": round(tp, 2),
                "平均持仓天": round(sum(days) / len(days), 1),
                "平均收益率%": round(sum(rets) / len(rets), 2),
                "最大盈利%": round(max(rets), 2),
                "最大亏损%": round(min(rets), 2),
                "年化收益率%": result.annual_return_pct,
                "最大回撤%": result.max_drawdown_pct,
                "期末资产": result.end_value,
            }])
            summary_df.to_excel(writer, sheet_name="策略汇总", index=False)

            # 按股票汇总
            stock_summary = trade_df.groupby("代码").agg(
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

    total_elapsed = time.time() - t_start
    timestamp(f"全部完成！总耗时 {total_elapsed:.1f}s ({total_elapsed/60:.1f}分钟)")

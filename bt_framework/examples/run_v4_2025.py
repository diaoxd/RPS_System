# -*- coding: utf-8 -*-
"""
V4 策略改进版 — 2024.09-2026.04 回测。

买入:
  F1: MA5 > MA10 > MA20 > MA60（多头排列，不要求斜率）
  F2: 近20日内有过涨停（涨幅≥9.8%）
  F3: CROSS(C, MA5) — 昨收在MA5下，今收上穿MA5

卖出:
  S1: 收盘价下穿让利修正_日线(PROT_ADJ) → 卖出
  S2: -10%固定止损

费用: 手续费+印花税 千分之1.5 (双边各0.075%)
资金: 100万初始, 单票固定1万, 复利计算

用法:
    cd c:/tool/RPS市场分析系统
    python bt_framework/examples/run_v4_2025.py
"""

import json
import os
import sys
import time
from collections import defaultdict

import numpy as np
import pandas as pd

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _PROJECT_ROOT)

from MyTT import MA, REF, COUNT
from SqlServerUtil import DBHelper
from bt_framework.engine import BacktestEngine
from bt_framework.block_pool import BlockPoolSelector
from bt_framework.base import BaseStrategy


class V4Strategy(BaseStrategy):
    """V4: F1(多头排列) + F2(涨停基因) + F3(CROSS MA5) + 条件式卖出"""

    def __init__(self, ma_short=5, ma_mid=10, ma_long=20, ma_xlong=60,
                 zt_lookback=20, zt_threshold=1.098):
        self._ms = ma_short
        self._mm = ma_mid
        self._ml = ma_long
        self._mx = ma_xlong
        self._zl = zt_lookback
        self._zt = zt_threshold

    @property
    def name(self):
        return (f"V4(严格四线开花MA5>MA10>MA20>MA60全向上"
                f"+涨停{self._zl}日+CROSS(C,MA{self._ms})"
                f"+卖出:PROT_ADJ下穿+-10%止损)")

    @property
    def params(self):
        return {
            "F1": "MA5>MA10>MA20>MA60, 四条均线斜率全>0",
            "F2": f"近{self._zl}日涨停基因(涨幅≥{self._zt})",
            "F3": f"CROSS(C,MA{self._ms}) — 昨收在MA5下，今收上穿",
            "卖出": "收盘下穿PROT_ADJ卖出；-10%固定止损",
        }

    def compute(self, df):
        C = df["Close"].values.astype(float)
        prev_close = (df["prev_close"].values.astype(float)
                      if "prev_close" in df.columns else REF(C, 1))

        MA5 = MA(C, self._ms)
        MA10 = MA(C, self._mm)
        MA20 = MA(C, self._ml)
        MA30 = MA(C, 30)
        MA60 = MA(C, self._mx)

        # ---- F1: 严格多头排列（四线开花：排序+斜率全>0） ----
        ma5_up = MA5 > REF(MA5, 1)
        ma10_up = MA10 > REF(MA10, 1)
        ma20_up = MA20 > REF(MA20, 1)
        ma60_up = MA60 > REF(MA60, 1)
        ma_order = (MA5 > MA10) & (MA10 > MA20) & (MA20 > MA60)
        cond_f1 = ma5_up & ma10_up & ma20_up & ma60_up & ma_order

        # ---- F2: 涨停基因（近20天内有过涨停） ----
        daily_ret = C / prev_close
        has_zt = daily_ret >= self._zt
        cond_f2 = COUNT(has_zt.astype(float), self._zl) >= 1

        # ---- F3: CROSS(C,MA5) — 昨收在MA5下，今收上穿 ----
        cross_ma5 = (C > MA5) & (REF(C, 1) <= REF(MA5, 1))
        cond_f3 = cross_ma5

        # ---- rps_signal：当天是否在板块池内 ----
        in_pool = df["rps_signal"].values.astype(bool) if "rps_signal" in df.columns else True

        # ---- 买入信号（仅在池内时生效） ----
        qualified = cond_f1 & cond_f2 & cond_f3 & in_pool
        buy = qualified & ~REF(qualified.astype(float), 1).astype(bool)

        # ---- PROT_ADJ（让利修正_日线） ----
        from bt_framework.examples.strategies.moving_stop_profit import compute_moving_stop
        lines = compute_moving_stop(df)
        prot_adj = lines["rangli_adjusted"].values

        # ---- 卖出信号：收盘价下穿让利修正_日线 ----
        sell_signal = (C < prot_adj) & (REF(C, 1) >= REF(prot_adj, 1))
        sell = sell_signal

        # ---- 写入 DataFrame ----
        df["signal"] = 0
        df.loc[pd.Series(buy.astype(bool), index=df.index), "signal"] = 1
        df.loc[pd.Series(sell, index=df.index), "signal"] = -1
        df["price"] = C
        df["prot_adj"] = prot_adj

        valid = ~np.isnan(MA60) & ~np.isnan(MA30) & ~np.isnan(prot_adj)
        return df.loc[valid]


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
# 回测参数
# ============================================================
START_DATE = "2024-09-01"
END_DATE = "2026-04-30"
POOL_TAGS = ["核心", "新兴", "趋势"]
INITIAL_CASH = 1_000_000
COMMISSION = 0.00075
MAX_PER_STOCK = 0.1
N_JOBS = 1

print("=" * 60)
print("V4 策略 — 2024.09-2026.04 回测")
print("=" * 60)
print(f"回测区间: {START_DATE} → {END_DATE}")
print(f"初始资金: {INITIAL_CASH:,.0f}")
print(f"手续费率: {COMMISSION:.4f} ({COMMISSION*2*100:.2f}% 双边)")
print(f"单票上限: {MAX_PER_STOCK*100:.0f}%")
print(f"卖出逻辑: PROT_ADJ下穿卖出 + -10%固定止损")
print()

_total_start = time.time()

# ============================================================
# 1. 数据库连接 + 板块池加载
# ============================================================
_t1 = time.time()
print("=" * 60)
print("1. 数据库连接 + 加载核心池")
print("=" * 60)

cfg = load_sqlserver_config()
db = DBHelper(cfg["host"], cfg["database"], cfg["user"], cfg["password"])

pool = BlockPoolSelector(db_helper=db)
date = pd.Timestamp(START_DATE)
pools = pool.identify_pools(date, debug=True)

target_blocks = [c for c, t in pools.items() if t in POOL_TAGS]
print(f"核心池板块数: {len(target_blocks)}")
_t1_elapsed = time.time() - _t1
print(f"  >>> 耗时: {_t1_elapsed:.1f}s")

# ============================================================
# 2. 初始化策略 & 引擎
# ============================================================
_t2 = time.time()
print(f"\n{'=' * 60}")
print("2. 初始化策略 & 引擎")
print("=" * 60)

strategy = V4Strategy()
print(f"  策略: {strategy.name}")
print(f"  参数: {strategy.params}")

engine = BacktestEngine(verbose=True, n_jobs=N_JOBS)
engine.set_block_pool(pool, tags=POOL_TAGS)
engine.set_strategy(strategy)
engine.set_cash(INITIAL_CASH)
engine.set_commission(COMMISSION)
engine.set_fixed_per_stock(10000)  # 每只股票固定1万元
engine.set_stop_loss(0.10)  # -10%固定止损
engine.set_v4_conditional_sell(True)
engine.set_profit_protection(False)
engine.set_date_range(START_DATE, END_DATE)
_t2_elapsed = time.time() - _t2

# ============================================================
# 3. 运行回测（包含数据加载+信号计算+逐日回测）
# ============================================================
_t3 = time.time()
print(f"\n{'=' * 60}")
print(f"3. 运行回测: {START_DATE} → {END_DATE}")
print("=" * 60)

result = engine.run()
_t3_elapsed = time.time() - _t3
print(f"  >>> 回测总耗时: {_t3_elapsed:.1f}s")

# ============================================================
# 4. 配对买卖 → 完整交易记录
# ============================================================
_t4 = time.time()
buy_map = {}
closed_trades = []
open_positions = []

for t in result.trades:
    if t.action == "buy":
        buy_map.setdefault(t.code, []).append(t)
    elif t.action == "sell":
        if t.code in buy_map and buy_map[t.code]:
            buy_rec = buy_map[t.code].pop(0)
            closed_trades.append((buy_rec, t))

for code, buys in buy_map.items():
    for b in buys:
        open_positions.append(b)

closed_trades.sort(key=lambda x: x[0].date)
_t4_elapsed = time.time() - _t4

# ============================================================
# 5. 统计汇总
# ============================================================
_t5 = time.time()
print(f"\n{'=' * 120}")
print("5. 回测结果统计")
print("=" * 120)

total_win = sum(1 for _, s in closed_trades if s.pnl > 0)
total_loss = sum(1 for _, s in closed_trades if s.pnl <= 0)
total_closed = len(closed_trades)
total_pnl = sum(s.pnl for _, s in closed_trades)
total_commission = sum(t.commission for t in result.trades)

if total_closed > 0:
    win_rate = total_win / total_closed * 100

    hold_days_list = [s.hold_days for _, s in closed_trades if s.hold_days > 0]
    avg_hold = sum(hold_days_list) / len(hold_days_list) if hold_days_list else 0
    max_hold = max(hold_days_list) if hold_days_list else 0
    min_hold = min(hold_days_list) if hold_days_list else 0

    pnl_list = [s.pnl for _, s in closed_trades]
    max_win_val = max(pnl_list)
    max_loss_val = min(pnl_list)
    avg_pnl = total_pnl / total_closed

    print(f"\n  ── 交易统计 ──")
    print(f"  总交易次数:     {total_closed}")
    print(f"  盈利次数:       {total_win}")
    print(f"  亏损次数:       {total_loss}")
    print(f"  胜率:           {win_rate:.1f}%")
    print(f"  未平仓:         {len(open_positions)}")

    print(f"\n  ── 收益统计 ──")
    print(f"  总盈亏:         {total_pnl:+,.0f} 元")
    print(f"  总手续费:       {total_commission:,.0f} 元")
    print(f"  最大单笔盈利:   {max_win_val:+,.0f} 元")
    print(f"  最大单笔亏损:   {max_loss_val:+,.0f} 元")
    print(f"  平均每笔盈亏:   {avg_pnl:+,.0f} 元")

    print(f"\n  ── 持仓分析 ──")
    print(f"  平均持仓天数:   {avg_hold:.1f} 天")
    print(f"  最短持仓:       {min_hold} 天")
    print(f"  最长持仓:       {max_hold} 天")

    # 按卖出原因统计
    print(f"\n  ── 卖出原因分布 ──")
    reason_stats = defaultdict(lambda: {"count": 0, "pnl": 0.0, "hold_days": []})
    for _, s in closed_trades:
        reason_stats[s.reason]["count"] += 1
        reason_stats[s.reason]["pnl"] += s.pnl
        reason_stats[s.reason]["hold_days"].append(s.hold_days)

    for reason, stats in sorted(reason_stats.items(), key=lambda x: -x[1]["count"]):
        avg_h = sum(stats["hold_days"]) / len(stats["hold_days"])
        wr = sum(1 for d in stats["hold_days"] if d > 0)
        # 胜率（按原因）
        wr_pct = sum(1 for _, s in closed_trades if s.reason == reason and s.pnl > 0)
        wr_pct = wr_pct / stats["count"] * 100 if stats["count"] > 0 else 0
        print(f"    {reason}: {stats['count']}笔, "
              f"盈亏合计 {stats['pnl']:+,.0f}元, "
              f"平均持仓 {avg_h:.0f}天, "
              f"胜率 {wr_pct:.0f}%")

    # 月度分布
    print(f"\n  ── 月度交易分布 ──")
    monthly = defaultdict(lambda: {"buy": 0, "sell": 0, "pnl": 0.0})
    for b, s in closed_trades:
        m = b.date[:7]
        monthly[m]["buy"] += 1
        monthly[m]["sell"] += 1
        monthly[m]["pnl"] += s.pnl

    for m in sorted(monthly.keys()):
        st = monthly[m]
        print(f"    {m}: 交易{st['buy']}笔, 盈亏{st['pnl']:+,.0f}元")

else:
    print("\n  无已平仓交易")
    win_rate = 0
    avg_pnl = 0

_t5_elapsed = time.time() - _t5

# ============================================================
# 6. 引擎摘要
# ============================================================
print(result)

# ============================================================
# 7. 导出 Excel
# ============================================================
_t6 = time.time()
output_dir = os.path.join(_PROJECT_ROOT, "reports")
os.makedirs(output_dir, exist_ok=True)
filename = f"引擎回测_V4_stop10pct_{START_DATE}_{END_DATE}.xlsx"
filepath = os.path.join(output_dir, filename)

trade_rows = []
for b, s in closed_trades:
    ret_pct = (s.price - b.price) / b.price * 100
    trade_rows.append({
        "股票代码": b.code, "买入日期": b.date, "买入价": round(b.price, 2),
        "卖出日期": s.date, "卖出价": round(s.price, 2),
        "持仓天数": s.hold_days, "收益率%": round(ret_pct, 2),
        "盈亏金额": round(s.pnl, 2),
        "买入原因": getattr(b, "reason", "F1+F2+F3") or "F1+F2+F3",
        "卖出原因": s.reason,
    })
df_trades = pd.DataFrame(trade_rows)

# 未平仓
open_rows = []
for b in open_positions:
    open_rows.append({
        "股票代码": b.code, "买入日期": b.date, "买入价": round(b.price, 2),
        "持仓数量": b.shares, "买入金额": round(b.amount, 2),
    })
df_open = pd.DataFrame(open_rows)

# 每日净值
df_equity = pd.DataFrame(result.daily_equity, columns=["日期", "总资产"])
df_equity["日期"] = df_equity["日期"].astype(str)
df_equity["收益率%"] = (df_equity["总资产"] / result.start_cash - 1) * 100
peak = df_equity["总资产"].cummax()
df_equity["回撤%"] = ((peak - df_equity["总资产"]) / peak) * 100

# 汇总统计
summary_data = {
    "指标": [
        "回测区间", "策略版本", "卖出模式", "初始资金", "期末总资产", "总收益率",
        "年化收益率", "最大回撤", "回撤天数",
        "总交易次数(已平仓)", "未平仓数", "盈利次数", "亏损次数", "胜率",
        "总盈亏(元)", "总手续费(元)", "平均每笔盈亏(元)",
        "最大单笔盈利(元)", "最大单笔亏损(元)",
        "平均持仓(天)", "最短持仓(天)", "最长持仓(天)",
    ],
    "数值": [
        f"{START_DATE} ~ {END_DATE}",
        "V4(四线开花+涨停+CROSS+买入日最低价止损)",
        "PROT_ADJ下穿 + 买入日最低价止损",
        f"{result.start_cash:,.0f}", f"{result.end_value:,.2f}",
        f"{result.total_return_pct:.2f}%", f"{result.annual_return_pct:.2f}%",
        f"{result.max_drawdown_pct:.2f}%", str(result.max_drawdown_days),
        str(total_closed), str(len(open_positions)),
        str(total_win), str(total_loss), f"{win_rate:.1f}%" if total_closed else "N/A",
        f"{total_pnl:+,.0f}", f"{result.total_commission:,.0f}",
        f"{avg_pnl:+,.0f}" if total_closed else "N/A",
        f"{max_win_val:+,.0f}" if total_closed else "N/A",
        f"{max_loss_val:+,.0f}" if total_closed else "N/A",
        f"{avg_hold:.1f}" if total_closed else "N/A",
        str(min_hold) if total_closed else "N/A",
        str(max_hold) if total_closed else "N/A",
    ],
}
df_summary = pd.DataFrame(summary_data)

# 月度统计
monthly = defaultdict(lambda: {"交易笔数": 0, "盈亏合计": 0.0})
for b, s in closed_trades:
    m = b.date[:7]
    monthly[m]["交易笔数"] += 1
    monthly[m]["盈亏合计"] += s.pnl
monthly_rows = [{"月份": m, "交易笔数": s["交易笔数"], "盈亏合计": round(s["盈亏合计"], 2)}
                for m, s in sorted(monthly.items())]
df_monthly = pd.DataFrame(monthly_rows)

# 卖出原因统计
reason_stats = defaultdict(lambda: {"笔数": 0, "盈亏合计": 0.0, "持仓合计": 0})
for _, s in closed_trades:
    reason_stats[s.reason]["笔数"] += 1
    reason_stats[s.reason]["盈亏合计"] += s.pnl
    reason_stats[s.reason]["持仓合计"] += s.hold_days
reason_rows = []
for reason, stats in sorted(reason_stats.items(), key=lambda x: -x[1]["笔数"]):
    avg_h = stats["持仓合计"] / stats["笔数"] if stats["笔数"] > 0 else 0
    wr = sum(1 for _, s in closed_trades if s.reason == reason and s.pnl > 0)
    wr_pct = wr / stats["笔数"] * 100 if stats["笔数"] > 0 else 0
    reason_rows.append({
        "卖出原因": reason, "笔数": stats["笔数"],
        "盈亏合计": round(stats["盈亏合计"], 2),
        "平均持仓天": round(avg_h, 1), "胜率%": round(wr_pct, 1),
    })
df_reason = pd.DataFrame(reason_rows)

with pd.ExcelWriter(filepath, engine="openpyxl") as writer:
    df_trades.to_excel(writer, sheet_name="交易明细", index=False)
    if not df_open.empty:
        df_open.to_excel(writer, sheet_name="未平仓", index=False)
    df_equity.to_excel(writer, sheet_name="每日净值", index=False)
    df_summary.to_excel(writer, sheet_name="汇总统计", index=False)
    df_monthly.to_excel(writer, sheet_name="月度分布", index=False)
    df_reason.to_excel(writer, sheet_name="卖出原因", index=False)

_t6_elapsed = time.time() - _t6
print(f"\nExcel 已导出: {filepath}")

# ============================================================
# 8. 耗时汇总
# ============================================================
_total_elapsed = time.time() - _total_start
print(f"\n{'=' * 60}")
print("各模块耗时汇总")
print("=" * 60)
print(f"  1. 数据库连接+板块池:    {_t1_elapsed:>6.1f}s")
print(f"  2. 策略&引擎初始化:      {_t2_elapsed:>6.1f}s")
print(f"  3. 回测执行(含数据+信号): {_t3_elapsed:>6.1f}s")
print(f"  4. 买卖配对:             {_t4_elapsed:>6.1f}s")
print(f"  5. 统计汇总:             {_t5_elapsed:>6.1f}s")
print(f"  6. Excel导出:            {_t6_elapsed:>6.1f}s")
print(f"  ─────────────────────────────")
print(f"  总耗时:                  {_total_elapsed:>6.1f}s")
print(f"\nV4 回测完成。")

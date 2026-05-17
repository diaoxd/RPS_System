# -*- coding: utf-8 -*-
"""单股测试：泰晶科技(603738) — 涨停箱体突破 + 分层仓位管理"""

import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _PROJECT_ROOT)

from bt_framework.engine import BacktestEngine
from bt_framework.examples.strategies.box_breakout_position_strategy import BoxBreakoutPositionStrategy


def main():
    print("=" * 60)
    print("单股测试: 泰晶科技 (603738)")
    print("策略: 涨停箱体突破 + 分层仓位管理")
    print("=" * 60)

    engine = BacktestEngine(verbose=True, n_jobs=1)
    engine.stock_codes = ["603738"]  # 预设股票，跳过池发现
    engine.set_strategy(BoxBreakoutPositionStrategy())
    engine.set_cash(1_000_000)
    engine.set_commission(0.00075)
    engine.set_max_per_stock(1.0)  # 单股测试，允许满仓
    engine.set_position_mgmt(True)
    engine.set_date_range("2024-09-01", "2026-04-30")

    result = engine.run()

    # ── 交易配对 ──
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

    # ── 打印所有交易 ──
    print(f"\n{'=' * 140}")
    print(f"交易明细 — 共 {len(closed_trades)} 笔已平仓, {len(open_positions)} 笔未平仓")
    print(f"{'=' * 140}")

    for bi, (b, s) in enumerate(closed_trades):
        ret_pct = (s.price - b.price) / b.price * 100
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
            f"  #{bi+1:<4d} {b.code}  "
            f"买 {b.date} @{b.price:>8.2f} ({b.shares}股) → "
            f"卖 {s.date} @{s.price:>8.2f} ({s.shares}股)  │  "
            f"持仓{s.hold_days:>3d}天  │  "
            f"收益{ret_pct:>+7.2f}%  │  "
            f"盈亏{s.pnl:>+10,.0f}元  │  "
            f"原因: {s.reason}  │  "
            f"{reason_extra}"
        )

    # ── 统计 ──
    if closed_trades:
        total_win = sum(1 for _, s in closed_trades if s.pnl > 0)
        total_loss = sum(1 for _, s in closed_trades if s.pnl <= 0)
        total_pnl = sum(s.pnl for _, s in closed_trades)

        print(f"\n  ── 统计 ──")
        print(f"  总交易: {len(closed_trades)} | 盈利: {total_win} | 亏损: {total_loss} | "
              f"胜率: {total_win/len(closed_trades)*100:.1f}%")
        print(f"  总盈亏: {total_pnl:+,.0f} 元")

        # 按卖出原因统计
        from collections import defaultdict
        reason_stats = defaultdict(lambda: {"count": 0, "pnl": 0.0})
        for _, s in closed_trades:
            reason_stats[s.reason]["count"] += 1
            reason_stats[s.reason]["pnl"] += s.pnl
        print(f"\n  ── 卖出原因分布 ──")
        for reason, stats in sorted(reason_stats.items(), key=lambda x: -x[1]["count"]):
            print(f"    {reason}: {stats['count']}笔, 盈亏合计 {stats['pnl']:+,.0f}元")

    # ── 引擎摘要 ──
    print(f"\n{result}")

    # ── 所有 trades 原始记录 ──
    print(f"\n{'=' * 140}")
    print(f"原始交易记录 (共 {len(result.trades)} 条)")
    print(f"{'=' * 140}")
    for t in result.trades:
        print(f"  {t.action:4s} {t.code} {t.date} @{t.price:>8.2f}  {t.shares:>6d}股  "
              f"金额{t.amount:>12,.0f}元  "
              f"佣金{t.commission:>8.2f}  "
              f"理由: {t.reason}  "
              f"盈亏: {t.pnl:>+10,.0f}元" if t.pnl else "")


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
端到端基准：从扩展数据读取个股 RPS 宽表 → 附加合并键 → 扫描前复权导出 → merge。

用法（在项目根目录）::

    python -m RPS_FINAL_06.benchmark_stock_rps_qfq_merge

可选环境变量::

    STOCK_RPS_BENCHMARK_SEED   随机抽股种子（整数），便于复现
    STOCK_RPS_BENCHMARK_ROWS   最近若干个交易日，默认 10
    STOCK_RPS_BENCHMARK_CODE   指定 6 位代码（如 600000），不指定则随机一股
"""

from __future__ import annotations

import os
import random
import sys
import time

import pandas as pd

# 项目根须在 path 上（与 unittest 一致）
def _ensure_project_root() -> None:
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(here)
    if root not in sys.path:
        sys.path.insert(0, root)


def main() -> int:
    _ensure_project_root()
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except (OSError, ValueError):
            pass

    from rps.extdata_stock_rps import load_all_stock_rps_merged
    from rps_report_final_06 import 多周期报告配置, 板块Rps分析服务

    from RPS_FINAL_06.stock_rps_qfq_merge import (
        attach_merge_keys_on_stock_rps_merged,
        load_qfq_ohlcv_long_from_export_dir,
        merge_stock_rps_with_qfq_ohlcv,
    )

    seed_s = os.environ.get("STOCK_RPS_BENCHMARK_SEED", "").strip()
    if seed_s.isdigit():
        random.seed(int(seed_s))
    n_show = 10
    try:
        n_show = max(1, int(os.environ.get("STOCK_RPS_BENCHMARK_ROWS", "10")))
    except ValueError:
        pass

    pick_code = os.environ.get("STOCK_RPS_BENCHMARK_CODE", "").strip()
    if pick_code:
        digits = "".join(ch for ch in pick_code if ch.isdigit())
        pick_code = digits[-6:].zfill(6) if len(digits) >= 6 else ""

    cfg = 多周期报告配置()
    svc = 板块Rps分析服务(cfg)

    t_all = time.perf_counter()

    t0 = time.perf_counter()
    merged = load_all_stock_rps_merged(base_dir=None, scale_0_100=True)
    t_load_rps = time.perf_counter() - t0
    if merged is None or merged.empty:
        print("[benchmark] load_all_stock_rps_merged: 无数据，请检查扩展数据目录。")
        return 1
    print(f"[benchmark] [1] load_all_stock_rps_merged: {t_load_rps:.3f}s, rows={len(merged)}")

    t1 = time.perf_counter()
    left = attach_merge_keys_on_stock_rps_merged(
        merged, svc.normalize_code, max_days=cfg.max_days
    )
    t_keys = time.perf_counter() - t1
    if left.empty:
        print("[benchmark] attach_merge_keys 后为空。")
        return 1
    print(
        f"[benchmark] [2] attach_merge_keys (max_days={cfg.max_days}): {t_keys:.3f}s, "
        f"rows={len(left)}, stocks={left['_c'].nunique()}, trade_days={left['date_int'].nunique()}"
    )

    target_codes = set(left["_c"].unique().tolist())
    target_dates = {int(x) for x in left["date_int"].unique()}

    export_dir = cfg.tdx_day_export_dir
    if not os.path.isdir(export_dir):
        print(f"[benchmark] 前复权目录不存在: {export_dir}")
        return 1

    t2 = time.perf_counter()
    qfq = load_qfq_ohlcv_long_from_export_dir(
        export_dir,
        target_codes,
        target_dates,
        code_to_name=None,
    )
    t_qfq = time.perf_counter() - t2
    print(f"[benchmark] [3] load_qfq_ohlcv_long_from_export_dir: {t_qfq:.3f}s, rows={len(qfq)}")

    t3 = time.perf_counter()
    out = merge_stock_rps_with_qfq_ohlcv(left, qfq, how="left")
    t_merge = time.perf_counter() - t3
    print(f"[benchmark] [4] merge_stock_rps_with_qfq_ohlcv: {t_merge:.3f}s, rows={len(out)}")

    total = time.perf_counter() - t_all
    print(f"[benchmark] TOTAL (rps+keys+qfq+merge): {total:.3f}s")

    codes = out["_c"].drop_duplicates().tolist()
    if pick_code:
        if pick_code not in set(codes):
            print(f"[benchmark] STOCK_RPS_BENCHMARK_CODE={pick_code} 不在合并结果中，改随机抽取。")
            pick = random.choice(codes)
        else:
            pick = pick_code
    else:
        pick = random.choice(codes)

    sub = out[out["_c"] == pick].sort_values("date_int", ascending=False).head(n_show)
    rps_cols = [c for c in ("RPS120", "RPS60", "RPS20", "RPS10", "RPS5") if c in sub.columns]
    qfq_cols = [
        c
        for c in (
            "qfq_open",
            "qfq_high",
            "qfq_low",
            "qfq_close",
            "volume",
            "amount",
            "pct_chg",
        )
        if c in sub.columns
    ]
    # 顺序：日期 → 全部 RPS → 换手率 → 前复权 OHLCV/量额/涨跌 → 名称
    cols_order = (
        ["_c", "date_int"]
        + rps_cols
        + (["turnover_rate"] if "turnover_rate" in sub.columns else [])
        + qfq_cols
        + (["stock_name_qfq"] if "stock_name_qfq" in sub.columns else [])
    )
    use = [c for c in cols_order if c in sub.columns]

    print()
    print("=" * 72)
    print(f"  单只股票最近 {n_show} 个交易日：RPS + 换手率 + 前复权（_c={pick}）")
    print("=" * 72)
    if not rps_cols:
        print("  [警告] 宽表中无 RPS* 列，请检查 extdata。")
    if "turnover_rate" not in sub.columns:
        print("  [提示] 无 turnover_rate：若无 extdata_11.dat 或未配置第11号扩展数据，换手率为空列。")
    if "qfq_close" in sub.columns and sub["qfq_close"].isna().all():
        print("  [提示] 前复权数据全为空：请检查 tdx_day_export_dir 下是否已导出该股 1day。")
    with pd.option_context("display.max_columns", None, "display.width", 220, "display.max_rows", 20):
        print(sub[use].to_string(index=False))
    print("=" * 72)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

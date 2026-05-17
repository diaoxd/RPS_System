#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
按「extdata 合并板块 RPS 宽表」与库表对比，找出 **在宽表有日、库中尚无该日任一行** 的 trade_date，
依次：补板块 RPS → 暂存差额日期 → 拉取今日成分股入库 → 仅对差额日补个股 RPS。

不依赖严谨交易日历；后期可换用 ``TimeUtil`` 与更细的缺口判断。
"""

from __future__ import annotations

import json
import os
import time
from datetime import date, datetime

import pandas as pd

from RPS_FINAL_06.block_rps_analysis_service import BoardRpsAnalysisService
from RPS_FINAL_06.board_rps_sql_writer import BoardRpsSqlWriter
from RPS_FINAL_06.config import RpsFinal06Config
from RPS_FINAL_06.sector_constituents_daily_importer import SectorConstituentsDailyImporter
from RPS_FINAL_06.stock_rps_sql_writer import StockRpsSqlWriter


def _norm_dates_series(s: pd.Series) -> pd.Series:
    if pd.api.types.is_datetime64_any_dtype(s):
        return s.dt.date
    return pd.to_datetime(s, errors="coerce").dt.date


def _persist_gap_dates(cache_dir: str, gap_dates: list[date]) -> str:
    os.makedirs(cache_dir, exist_ok=True)
    path = os.path.join(cache_dir, "last_gap_trade_dates.json")
    payload = {
        "gap_trade_dates": [d.isoformat() for d in gap_dates],
        "written_at": datetime.now().isoformat(timespec="seconds"),
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    return path


def run_gap_backfill_ingest() -> dict:
    """
    执行缺口回填流水线。

    返回:
        ok、board_inserted、stock_inserted、sector_inserted、sector_ok、
        db_latest_trade_date、ext_trade_date_min/max、gap_trade_dates、gap_json_path、errors、elapsed_s
    """
    t0 = time.perf_counter()
    result: dict = {
        "ok": True,
        "board_inserted": 0,
        "stock_inserted": 0,
        "sector_inserted": 0,
        "sector_ok": False,
        "db_latest_trade_date": None,
        "ext_trade_date_min": None,
        "ext_trade_date_max": None,
        "gap_trade_dates": [],
        "gap_json_path": "",
        "elapsed_s": 0.0,
        "errors": [],
    }
    print("[GAP] run_gap_backfill_ingest 开始")
    try:
        cfg = RpsFinal06Config()
        if not cfg.sqlserver_enabled():
            msg = "SQL Server 未启用，无法执行缺口回填。"
            print(f"[GAP] {msg}")
            result["ok"] = False
            result["errors"].append(msg)
            result["elapsed_s"] = round(time.perf_counter() - t0, 3)
            return result

        biz = BoardRpsAnalysisService(cfg)
        board_writer = BoardRpsSqlWriter(cfg)

        db_latest = board_writer.fetch_latest_trade_date()
        result["db_latest_trade_date"] = db_latest.isoformat() if db_latest else None

        print("[GAP] 构建报告上下文（extdata 板块 RPS）…")
        context = biz.build_report_context()
        db_board = biz.build_board_daily_db_frame(context)
        if db_board is None or db_board.empty:
            err = "board_daily_db_frame 为空，请检查通达信扩展数据 extdata。"
            print(f"[GAP] {err}")
            result["ok"] = False
            result["errors"].append(err)
            result["elapsed_s"] = round(time.perf_counter() - t0, 3)
            return result

        td_col = _norm_dates_series(db_board["trade_date"])
        ext_unique = sorted({d for d in td_col.dropna().tolist() if isinstance(d, date)})
        if not ext_unique:
            err = "板块宽表无有效 trade_date。"
            result["errors"].append(err)
            result["ok"] = False
            result["elapsed_s"] = round(time.perf_counter() - t0, 3)
            return result

        dmin, dmax = ext_unique[0], ext_unique[-1]
        result["ext_trade_date_min"] = dmin.isoformat()
        result["ext_trade_date_max"] = dmax.isoformat()

        sql_dates = board_writer.fetch_trade_dates_in_range(dmin, dmax)
        gap_set = {d for d in ext_unique if d not in sql_dates}
        gap_dates = sorted(gap_set)
        result["gap_trade_dates"] = [d.isoformat() for d in gap_dates]
        print(
            f"[GAP] 库内最新日={result['db_latest_trade_date']}, extdata 日区间=[{dmin} ~ {dmax}], "
            f"差额日 {len(gap_dates)} 个: {result['gap_trade_dates'][:12]}{'…' if len(gap_dates) > 12 else ''}"
        )

        try:
            gap_path = _persist_gap_dates(cfg.cache_dir, gap_dates)
            result["gap_json_path"] = gap_path
            print(f"[GAP] 差额日已写入 {gap_path}")
        except Exception as e:
            err = f"persist_gap_dates_failed: {e}"
            print(f"[GAP] {err}")
            result["errors"].append(err)

        if gap_dates:
            db_board_gap = db_board[td_col.isin(gap_dates)].copy()
            print(f"[GAP] 板块增量：候选行 {len(db_board_gap)} …")
            result["board_inserted"] = int(board_writer.write_daily_rps_incremental(db_board_gap))
        else:
            print("[GAP] 无差额交易日，跳过板块增量。")

        print("[GAP] 板块成分股增量（当前期望交易日快照）…")
        try:
            sec_ok, sec_n = SectorConstituentsDailyImporter(cfg).run_incremental(target_trade_date=None)
            result["sector_ok"] = bool(sec_ok)
            result["sector_inserted"] = int(sec_n or 0)
            if not sec_ok:
                result["errors"].append("sector_incremental_failed")
        except Exception as e:
            err = f"sector_incremental_failed: {e}"
            print(f"[GAP] {err}")
            result["ok"] = False
            result["sector_ok"] = False
            result["errors"].append(err)

        if gap_dates:
            print("[GAP] 个股 RPS 增量（仅差额日）…")
            try:
                db_stock = biz.build_stock_daily_db_frame()
                if db_stock is None or db_stock.empty:
                    print("[GAP] 个股宽表为空，跳过个股增量。")
                else:
                    s_td = _norm_dates_series(db_stock["trade_date"])
                    db_stock = db_stock[s_td.isin(gap_dates)].copy()
                    print(f"[GAP] 个股候选行 {len(db_stock)} …")
                    stock_writer = StockRpsSqlWriter(cfg)
                    result["stock_inserted"] = int(stock_writer.write_stock_daily_rps_incremental(db_stock))
            except Exception as e:
                err = f"stock_gap_incremental_failed: {e}"
                print(f"[GAP] {err}")
                result["ok"] = False
                result["errors"].append(err)
        else:
            print("[GAP] 无差额日，跳过个股缺口补数。")

    except Exception as e:
        err = f"gap_backfill_fatal: {e}"
        print(f"[GAP] {err}")
        result["ok"] = False
        result["errors"].append(err)
    finally:
        result["elapsed_s"] = round(time.perf_counter() - t0, 3)
        print(
            f"[GAP] 完成 ok={result['ok']} board={result['board_inserted']} stock={result['stock_inserted']} "
            f"sector={result['sector_inserted']} elapsed_s={result['elapsed_s']}"
        )
    return result

def main():
    run_gap_backfill_ingest()


if __name__ == "__main__":
    main()
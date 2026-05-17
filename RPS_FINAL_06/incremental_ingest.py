#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
【模块作用】提供与全量跑报告分离的增量入库流程，仅插入数据库中尚不存在的键。

供 API 或计划任务按需调用板块 RPS、个股 RPS、板块成分股三类入库。
"""

from __future__ import annotations

import time
from datetime import datetime

from RPS_FINAL_06.block_rps_analysis_service import BoardRpsAnalysisService
from RPS_FINAL_06.board_rps_sql_writer import BoardRpsSqlWriter
from RPS_FINAL_06.config import RpsFinal06Config
from RPS_FINAL_06.sector_constituents_daily_importer import SectorConstituentsDailyImporter
from RPS_FINAL_06.stock_rps_sql_writer import StockRpsSqlWriter


def run_incremental_ingest(
    include_board: bool = True,
    include_stock: bool = True,
    include_sector: bool = True,
    trade_date: str | None = None,
    write_mode: str | None = None,
) -> dict:
    """
    按开关执行三类增量入库；未配置 SQL Server 时直接返回 ok=False 与错误说明。

    参数:
        include_board: 是否执行板块 RPS 增量（先 build_report_context 再按日去重插入）。
        include_stock: 是否执行个股 RPS 增量。
        include_sector: 是否调用 tqcenter 拉成分股并增量写入 sector 表。
        trade_date: 可选，YYYY-MM-DD；若指定则仅保留该交易日的板块/个股行再入库。

    返回:
        含 ok、各类 inserted 计数、sector_ok、elapsed_s、errors 等字段的结果字典。
    """
    t0 = time.perf_counter()
    result = {
        "ok": True,
        "board_inserted": 0,
        "stock_inserted": 0,
        "sector_inserted": 0,
        "sector_ok": False,
        "elapsed_s": 0.0,
        "target_trade_date": "",
        "errors": [],
    }
    print(
        f"[INC] run_incremental_ingest start: include_board={include_board}, include_stock={include_stock}, "
        f"include_sector={include_sector}, trade_date={trade_date or ''}, write_mode={write_mode or ''}"
    )
    try:
        cfg = RpsFinal06Config()
        mode_raw = str(write_mode or cfg.sql_write_mode or "").strip().lower()
        use_overwrite = mode_raw in ("overwrite", "full", "replace")
        if not cfg.sqlserver_enabled():
            msg = "SQL Server 未启用，无法执行增量入库。"
            print(f"[INC] {msg}")
            result["ok"] = False
            result["errors"].append(msg)
            result["elapsed_s"] = round(time.perf_counter() - t0, 3)
            return result

        biz = BoardRpsAnalysisService(cfg)
        context = None
        target_trade_date = None
        if trade_date:
            try:
                target_trade_date = datetime.strptime(str(trade_date).strip(), "%Y-%m-%d").date()
                result["target_trade_date"] = target_trade_date.isoformat()
            except Exception:
                err = f"invalid_trade_date: {trade_date} (expected YYYY-MM-DD)"
                print(f"[INC] {err}")
                result["ok"] = False
                result["errors"].append(err)
                result["elapsed_s"] = round(time.perf_counter() - t0, 3)
                return result

        if include_board:
            try:
                t_db_board = time.perf_counter()
                mode = "overwrite" if use_overwrite else "incremental"
                print(f"[INC][板块RPS] 开始入库 mode={mode} ...")
                context = biz.build_report_context()
                db_board = biz.build_board_daily_db_frame(context)
                if target_trade_date is not None and db_board is not None and not db_board.empty:
                    db_board = db_board[db_board["trade_date"] == target_trade_date].copy()
                db_writer_board = BoardRpsSqlWriter(cfg)
                if use_overwrite:
                    result["board_inserted"] = int(db_writer_board.write_daily_rps(db_board))
                else:
                    db_board = cfg.trim_df_to_recent_trade_days(
                        db_board, cfg.sql_incremental_keep_trade_days, "板块RPS"
                    )
                    result["board_inserted"] = int(db_writer_board.write_daily_rps_incremental(db_board))
                print(
                    f"[INC][板块RPS] 结束：新增/写入 {result['board_inserted']} 条，"
                    f"耗时 {time.perf_counter() - t_db_board:.2f}s"
                )
            except Exception as e:
                err = f"board_incremental_failed: {e}"
                print(f"[INC] {err}")
                result["ok"] = False
                result["errors"].append(err)

        if include_stock:
            try:
                t_db_stock = time.perf_counter()
                mode = "overwrite" if use_overwrite else "incremental"
                print(f"[INC][个股RPS] 开始入库 mode={mode} ...")
                db_stock = biz.build_stock_daily_db_frame()
                if target_trade_date is not None and db_stock is not None and not db_stock.empty:
                    db_stock = db_stock[db_stock["trade_date"] == target_trade_date].copy()
                db_writer_stock = StockRpsSqlWriter(cfg)
                if use_overwrite:
                    result["stock_inserted"] = int(db_writer_stock.write_stock_daily_rps(db_stock))
                else:
                    db_stock = cfg.trim_df_to_recent_trade_days(
                        db_stock, cfg.sql_incremental_keep_trade_days, "个股RPS"
                    )
                    result["stock_inserted"] = int(db_writer_stock.write_stock_daily_rps_incremental(db_stock))
                print(
                    f"[INC][个股RPS] 结束：新增/写入 {result['stock_inserted']} 条，"
                    f"耗时 {time.perf_counter() - t_db_stock:.2f}s"
                )
            except Exception as e:
                err = f"stock_incremental_failed: {e}"
                print(f"[INC] {err}")
                result["ok"] = False
                result["errors"].append(err)

        if include_sector:
            try:
                t_db_sector = time.perf_counter()
                print("[INC][板块成分股映射] 开始入库 ...")
                sec_ok, sec_inserted = SectorConstituentsDailyImporter(cfg).run_incremental(
                    target_trade_date=target_trade_date
                )
                result["sector_ok"] = bool(sec_ok)
                result["sector_inserted"] = int(sec_inserted or 0)
                print(
                    f"[INC][板块成分股映射] 结束：新增/写入 {result['sector_inserted']} 条，"
                    f"ok={result['sector_ok']}，耗时 {time.perf_counter() - t_db_sector:.2f}s"
                )
                if not sec_ok:
                    result["ok"] = False
                    result["errors"].append("sector_incremental_failed")
            except Exception as e:
                err = f"sector_incremental_failed: {e}"
                print(f"[INC] {err}")
                result["ok"] = False
                result["sector_ok"] = False
                result["errors"].append(err)
    except Exception as e:
        err = f"incremental_ingest_fatal: {e}"
        print(f"[INC] {err}")
        result["ok"] = False
        result["errors"].append(err)
    finally:
        result["elapsed_s"] = round(time.perf_counter() - t0, 3)
        print(
            f"[INC] done: ok={result['ok']}, board={result['board_inserted']}, stock={result['stock_inserted']}, "
            f"sector={result['sector_inserted']}, sector_ok={result['sector_ok']}, elapsed_s={result['elapsed_s']}"
        )
    return result

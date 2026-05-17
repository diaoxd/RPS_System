#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""编排：板块分析 → 入库 → 图表 → HTML。"""

from __future__ import annotations

import os
import time

from RPS_FINAL_06.console_hints import print_run06_preparation_hints
from RPS_FINAL_06.block_rps_analysis_service import BoardRpsAnalysisService
from RPS_FINAL_06.board_rps_chart_exporter import BoardRpsChartExporter
from RPS_FINAL_06.board_rps_sql_writer import BoardRpsSqlWriter
from RPS_FINAL_06.config import RpsFinal06Config
from RPS_FINAL_06.multi_period_rps_report_page import MultiPeriodRpsReportPage
from RPS_FINAL_06.sector_constituents_daily_importer import SectorConstituentsDailyImporter
from RPS_FINAL_06.stock_rps_sql_writer import StockRpsSqlWriter


class MultiPeriodRpsReportRunner:
    """
    【作用】一键编排「扩展数据 → 报告上下文 → 可选 SQL 入库 → 板块图表 → 主报告 HTML」全流程。

    作为 `python -m RPS_FINAL_06` 的入口类，串联各业务与展现类，不负责具体算法实现。
    """

    def __init__(self):
        """
        实例化配置、板块分析服务、图表导出器与 HTML 页面生成器（无参，配置从磁盘/环境读取）。
        """
        self.config = RpsFinal06Config()
        self.biz = BoardRpsAnalysisService(self.config)
        self.chart = BoardRpsChartExporter(self.config)
        self.view = MultiPeriodRpsReportPage()

    def run(self) -> None:
        """
        执行完整报告任务：构建 context、写入板块/个股/成分股（若启用）、生成全部板块图、写出主 HTML。

        各阶段耗时通过 [TIMER][run06] 打印；异常时入库阶段单独捕获并打印，不中断后续图表与 HTML。
        """
        print_run06_preparation_hints()
        print()

        t0 = time.perf_counter()
        t_prev = t0

        def _mark(stage: str):
            nonlocal t_prev
            now = time.perf_counter()
            print(f"[TIMER][run06] {stage}: +{now - t_prev:.3f}s (total {now - t0:.3f}s)")
            t_prev = now

        print("=" * 60)
        print("RPS多周期分析报告（06：自包含，含板块+个股入库）")
        print("=" * 60)
        print(f"配置-板块读取时间: {self.config.read_tdx_blocks_time}")
        print(f"配置-RPS读取时间: {', '.join(self.config.read_tdx_rps_times)}")

        context = self.biz.build_report_context()
        _mark("build_report_context")
        print(f"block 映射命中: {context['n_hit_db']}")

        db_board = self.biz.build_board_daily_db_frame(context)
        _mark("build_board_daily_db_frame")
        db_stock = self.biz.build_stock_daily_db_frame()
        _mark("build_stock_daily_db_frame")

        if self.config.sqlserver_enabled():
            try:
                t_db_board = time.perf_counter()
                mode = "overwrite" if self.config.sql_write_mode_is_overwrite() else "incremental"
                print(f"[DB][板块RPS] 开始入库 mode={mode} ...")
                w_board = BoardRpsSqlWriter(self.config)
                if self.config.sql_write_mode_is_overwrite():
                    n_b = w_board.write_daily_rps(db_board)
                else:
                    db_board_inc = self.config.trim_df_to_recent_trade_days(
                        db_board, self.config.sql_incremental_keep_trade_days, "板块RPS"
                    )
                    n_b = w_board.write_daily_rps_incremental(db_board_inc)
                print(
                    f"[DB][板块RPS] 结束：新增/写入 {n_b} 条，耗时 {time.perf_counter() - t_db_board:.2f}s "
                    f"→ {self.config.sqlserver_db}.dbo.{self.config.sqlserver_table}"
                )
            except Exception as e:
                print(f"[DB] 板块入库失败: {e}")
            try:
                t_db_stock = time.perf_counter()
                mode = "overwrite" if self.config.sql_write_mode_is_overwrite() else "incremental"
                print(f"[DB][个股RPS] 开始入库 mode={mode} ...")
                w_stock = StockRpsSqlWriter(self.config)
                if self.config.sql_write_mode_is_overwrite():
                    n_s = w_stock.write_stock_daily_rps(db_stock)
                else:
                    db_stock_inc = self.config.trim_df_to_recent_trade_days(
                        db_stock, self.config.sql_incremental_keep_trade_days, "个股RPS"
                    )
                    n_s = w_stock.write_stock_daily_rps_incremental(db_stock_inc)
                print(
                    f"[DB][个股RPS] 结束：新增/写入 {n_s} 条，耗时 {time.perf_counter() - t_db_stock:.2f}s "
                    f"→ {self.config.sqlserver_db}.dbo.{self.config.sqlserver_stock_table}"
                )
            except Exception as e:
                print(f"[DB] 个股入库失败: {e}")
            if self.config.sector_constituents_import_enabled():
                try:
                    t_db_sector = time.perf_counter()
                    print("[DB][板块成分股映射] 开始入库 ...")
                    sec_ok, sec_inserted = SectorConstituentsDailyImporter(self.config).run()
                    print(
                        f"[DB][板块成分股映射] 结束：新增/写入 {int(sec_inserted or 0)} 条，"
                        f"ok={bool(sec_ok)}，耗时 {time.perf_counter() - t_db_sector:.2f}s "
                        f"→ {self.config.sqlserver_db}.dbo.{self.config.sector_stocks_table}"
                    )
                except Exception as e:
                    print(f"[成分股] 未预期错误: {e}")
        else:
            print("[DB] 未配置 SQL Server，跳过入库。")
        _mark("write_sql")

        self.chart.render_all_visible_block_charts(context["analysis_df"])
        _mark("render_all_visible_block_charts")

        html = self.view.build_report_html(context, self.config.default_days)
        _mark("build_report_html")
        out_path = os.path.join(self.config.reports_folder, self.config.output_filename)
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(html)
        _mark("write_report_file")

        print(f"主报告已生成: {out_path}")
        print(f"图表目录: {self.config.charts_folder}")
        print(f"[TIMER][run06] total_elapsed: {time.perf_counter() - t0:.3f}s")


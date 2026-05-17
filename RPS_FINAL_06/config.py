#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
RPS 多周期报告（06 重构包）集中配置。

所有路径、报告参数、调度时间、SQL Server 相关常量均在此类中初始化，
避免散落在各模块。
"""

from __future__ import annotations

import os
import sys

import pandas as pd

from project_config import get_cfg, load_project_config


class RpsFinal06Config:
    """
    【作用】集中管理 RPS 多周期报告（06 包）所需的全部路径、阈值、数据库连接与调度参数。

    从 project_config.json 与环境变量读取并合并，创建输出目录、调整 sys.path，
    供分析服务、入库、图表与 Web 缓存等模块注入使用。
    """

    # ----- 类级常量（非路径默认值，便于单测与引用） -----
    DEFAULT_OUTPUT_HTML_FILENAME: str = "RPS_多周期分析报告_06.html"
    """主报告 HTML 文件名（写入 reports 目录）。"""

    REPORT_CACHE_MODULE_NAME: str = "RPS_FINAL_06"
    """与 web 缓存 key 组合使用的模块标识（与 rps_report_final_06 的常量区分）。"""

    def __init__(self) -> None:
        """
        加载项目配置与环境变量，初始化所有路径、报告参数、SQL Server 与调度字段，
        并确保 reports/charts/cache 目录存在。
        """
        self._cfg = load_project_config()

        # 路径
        self.tdx_analysis_dir = os.environ.get(
            "TDX_ANALYSIS_DIR",
            get_cfg(
                self._cfg,
                "paths",
                "tdx_analysis_dir",
                default=r"e:\个人\个人备份\Users\diaox\PycharmProjects\获取热点板块及股票\通达信板块分析",
            ),
        )
        self.project_root = os.environ.get(
            "RPS_PROJECT_ROOT",
            get_cfg(self._cfg, "paths", "rps_project_root", default=os.path.dirname(self.tdx_analysis_dir)),
        )
        self.workflow_dir = os.path.join(self.project_root, "workflow")
        self.workspace_root = get_cfg(self._cfg, "paths", "workspace_root", default=r"c:\tool\RPS市场分析系统")
        self.tdx_hq_cache_dir = str(
            get_cfg(self._cfg, "paths", "tdx_hq_cache_dir", default="")
        ).strip()
        self.reports_folder = os.path.join(self.workspace_root, "reports")
        self.charts_folder = os.path.join(self.reports_folder, "charts")
        self.cache_dir = os.path.join(self.workspace_root, "cache")
        self.tdx_day_export_dir = get_cfg(
            self._cfg,
            "paths",
            "tdx_day_export_dir",
            default=r"C:\tool\Tdx MPV V1.24++\T0002\export\1day",
        )
        self.stock_code_name_mapping_csv = get_cfg(
            self._cfg,
            "paths",
            "stock_code_name_mapping_csv",
            default=os.path.join(self.workspace_root, "stock_code_name_mapping.csv"),
        )

        # 报告参数
        self.max_days = int(get_cfg(self._cfg, "report", "max_days", default=500))
        self.default_days = int(get_cfg(self._cfg, "report", "default_days", default=30))
        self.output_filename = self.DEFAULT_OUTPUT_HTML_FILENAME

        # 调度参数
        self.read_tdx_blocks_time = str(get_cfg(self._cfg, "schedule", "read_tdx_blocks_time", default="09:01"))
        self.read_tdx_rps_times = get_cfg(
            self._cfg,
            "schedule",
            "read_tdx_rps_times",
            default=["09:25", "10:25", "11:25", "13:30", "14:30", "15:30"],
        )

        # 工作区必须优先于「通达信板块分析」目录，否则会错误导入旧版 Tdx_ext_data_reader（缺个股 API）。
        _wr = os.path.abspath(self.workspace_root)
        if _wr in sys.path:
            sys.path.remove(_wr)
        sys.path.insert(0, _wr)
        if self.tdx_analysis_dir not in sys.path:
            sys.path.append(self.tdx_analysis_dir)
        if self.workflow_dir not in sys.path:
            sys.path.append(self.workflow_dir)

        os.makedirs(self.reports_folder, exist_ok=True)
        os.makedirs(self.charts_folder, exist_ok=True)
        os.makedirs(self.cache_dir, exist_ok=True)

        self.sqlserver_host = os.environ.get(
            "RPS_SQLSERVER_HOST", get_cfg(self._cfg, "sqlserver", "host", default="")
        ).strip()
        self.sqlserver_db = os.environ.get(
            "RPS_SQLSERVER_DB", get_cfg(self._cfg, "sqlserver", "database", default="")
        ).strip()
        self.sqlserver_user = os.environ.get(
            "RPS_SQLSERVER_USER", get_cfg(self._cfg, "sqlserver", "user", default="")
        ).strip()
        self.sqlserver_password = os.environ.get(
            "RPS_SQLSERVER_PASSWORD", get_cfg(self._cfg, "sqlserver", "password", default="")
        ).strip()
        self.sqlserver_table = os.environ.get(
            "RPS_SQLSERVER_TABLE", get_cfg(self._cfg, "sqlserver", "table", default="board_rps_daily")
        ).strip() or "board_rps_daily"
        self.sqlserver_stock_table = os.environ.get(
            "RPS_SQLSERVER_STOCK_TABLE", get_cfg(self._cfg, "sqlserver", "stock_table", default="stock_rps_daily")
        ).strip() or "stock_rps_daily"
        self.sector_stocks_table = os.environ.get(
            "RPS_SQLSERVER_SECTOR_STOCKS_TABLE",
            get_cfg(self._cfg, "sqlserver", "sector_stocks_table", default="sector_stocks_daily"),
        ).strip() or "sector_stocks_daily"
        self.sql_incremental_keep_trade_days = max(
            1,
            int(
                os.environ.get(
                    "RPS_SQL_INCREMENTAL_KEEP_DAYS",
                    get_cfg(self._cfg, "sqlserver", "incremental_keep_trade_days", default=3),
                )
                or 3
            ),
        )
        self.sql_write_mode = self._resolve_sql_write_mode()

    def is_sqlserver_enabled(self) -> bool:
        """判断四项连接信息（host/database/user/password）是否均已配置非空。"""
        return bool(self.sqlserver_host and self.sqlserver_db and self.sqlserver_user and self.sqlserver_password)

    def is_sector_constituents_import_enabled(self) -> bool:
        """
        是否启用「板块成分股每日入库」（依赖 tqcenter 与已登录客户端）。

        优先读环境变量 RPS_ENABLE_SECTOR_STOCKS_IMPORT（1/true/yes 开，0/false/off 关），
        未设置时读 project_config.sqlserver.sector_stocks_import，默认 False。
        """
        env = os.environ.get("RPS_ENABLE_SECTOR_STOCKS_IMPORT", "").strip().lower()
        if env in ("1", "true", "yes", "on"):
            return True
        if env in ("0", "false", "no", "off"):
            return False
        return bool(get_cfg(self._cfg, "sqlserver", "sector_stocks_import", default=False))

    # 兼容旧命名（便于与 rps_report_final_06 对照阅读）
    def sqlserver_enabled(self) -> bool:
        """与 is_sqlserver_enabled() 相同，保留旧方法名以对照单文件版脚本。"""
        return self.is_sqlserver_enabled()

    def sector_constituents_import_enabled(self) -> bool:
        """与 is_sector_constituents_import_enabled() 相同，保留旧方法名。"""
        return self.is_sector_constituents_import_enabled()

    def sector_stocks_use_tdxzs3_whitelist(self) -> bool:
        """
        成分股入库是否仅保留 tdxzs3.cfg 中出现的板块（hy+gn+yjhy），避免 tq 全量板块脏数据。

        环境变量 RPS_SECTOR_STOCKS_TDXZS3_WHITELIST：1/true 开、0/false 关；
        未设置时读 project_config.sqlserver.sector_stocks_use_tdxzs3_whitelist，默认 True。
        """
        env = os.environ.get("RPS_SECTOR_STOCKS_TDXZS3_WHITELIST", "").strip().lower()
        if env in ("0", "false", "no", "off"):
            return False
        if env in ("1", "true", "yes", "on"):
            return True
        return bool(get_cfg(self._cfg, "sqlserver", "sector_stocks_use_tdxzs3_whitelist", default=True))

    def _resolve_sql_write_mode(self) -> str:
        """
        SQL 写入模式：
        - incremental（默认）：仅插入不存在的 (trade_date, code)
        - overwrite：按日期区间删除后重写（历史兼容行为）
        """
        raw = os.environ.get(
            "RPS_SQL_WRITE_MODE",
            get_cfg(self._cfg, "sqlserver", "write_mode", default="incremental"),
        )
        s = str(raw or "").strip().lower()
        if s in ("overwrite", "full", "replace"):
            return "overwrite"
        return "incremental"

    def sql_write_mode_is_overwrite(self) -> bool:
        return self.sql_write_mode == "overwrite"

    @staticmethod
    def trim_df_to_recent_trade_days(df: pd.DataFrame, keep_days: int, label: str) -> pd.DataFrame:
        """
        增量写库前仅保留最近 N 个交易日候选，避免将整窗历史重复灌入临时表。
        历史缺口由 gap-backfill 专门处理。
        """
        if df is None or df.empty or "trade_date" not in df.columns:
            return df
        days = sorted(df["trade_date"].dropna().unique())
        if len(days) <= keep_days:
            return df
        keep_set = set(days[-keep_days:])
        out = df[df["trade_date"].isin(keep_set)].copy()
        print(
            f"[INC][{label}] 候选按最近交易日裁剪: {len(df)} -> {len(out)} "
            f"(keep_days={keep_days}, range={min(keep_set)}~{max(keep_set)})"
        )
        return out

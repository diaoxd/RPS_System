#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
【包作用】RPS 多周期报告第 06 版的面向对象实现，与根目录 ``rps_report_final_06.py`` 并行存在、行为对齐。

主要入口：
- ``MultiPeriodRpsReportRunner``：一键生成主报告与图表
- ``run_incremental_ingest``：板块/个股/成分股增量入库
- ``RpsFinal06Config``：集中配置与常量
"""

from RPS_FINAL_06.config import RpsFinal06Config
from RPS_FINAL_06.incremental_ingest import run_incremental_ingest
from RPS_FINAL_06.multi_period_rps_report_runner import MultiPeriodRpsReportRunner

__all__ = [
    "RpsFinal06Config",
    "MultiPeriodRpsReportRunner",
    "run_incremental_ingest",
]

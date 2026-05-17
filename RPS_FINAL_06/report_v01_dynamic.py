#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
v01 动态报告实现已迁移至项目根目录 `rps_report_final_07.py`。

本模块保留同名导出，供旧 import 路径兼容（测试、历史代码）。
"""

from __future__ import annotations

import os
import sys

_erp = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _erp not in sys.path:
    sys.path.insert(0, _erp)

from rps_report_final_07 import (  # noqa: F401
    _safe_ident,
    board_rps_table_fingerprint,
    build_v01_meta_dict,
    build_v01_payload,
    build_v01_suggest_range_dict,
    default_trade_date_window,
    get_v01_payload_cached,
    get_v01_payload_for_request,
    invalidate_v01_memory_cache,
    sql_date_bounds,
    snap_trade_date_on_or_before,
    trade_date_window_ending_at,
)

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
【作用】为 Web 端「是否需要重算报告」提供 extdata 与代码版本指纹；与 Flask web_app 约定三段式 key。

切换报告入口到本包后，应让 web_app 引用本模块，使缓存随 RPS_FINAL_06 代码变更失效。
"""

from __future__ import annotations

import importlib.util
import os

from project_config import get_cfg, load_project_config

from RPS_FINAL_06.config import RpsFinal06Config

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 与 web 缓存 key 第三段一致（勿随意改名）
REPORT_CACHE_MODULE_NAME = RpsFinal06Config.REPORT_CACHE_MODULE_NAME


def extdata_dat_paths_for_cache(extdata_dir: str | None = None) -> list:
    """
    列出参与缓存失效判断的 extdata_1.dat～extdata_11.dat 绝对路径列表（含个股换手率 extdata_11）。

    若未传 extdata_dir，则依次尝试配置、Tdx_ext_data_reader.DEFAULT_EXTDATA_DIR、工作区根目录。

    返回:
        长度为 11 的路径列表，与扩展数据文件编号一致。
    """
    cfg = load_project_config()
    wr = os.path.abspath(get_cfg(cfg, "paths", "workspace_root", default=_PROJECT_ROOT))
    if extdata_dir:
        base = extdata_dir
    else:
        base = get_cfg(cfg, "paths", "tdx_extdata_dir", default="")
        tdx_path = os.path.join(wr, "Tdx_ext_data_reader.py")
        if os.path.isfile(tdx_path):
            spec = importlib.util.spec_from_file_location("_tdx_ext_cache_probe_rps_final_06", tdx_path)
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                base = getattr(mod, "DEFAULT_EXTDATA_DIR", None) or base
    if not base:
        base = wr
    return [os.path.join(base, f"extdata_{i}.dat") for i in range(1, 12)]


def extdata_mtime_cache_key(extdata_dir: str | None = None) -> str:
    """
    取上述 11 个文件中最新修改时间的毫秒时间戳字符串；任一路径缺失则该文件 mtime 视为 0。

    用于缓存 key 第一段，表示扩展数据是否更新。
    """
    mt = []
    for p in extdata_dat_paths_for_cache(extdata_dir):
        try:
            mt.append(os.path.getmtime(p))
        except OSError:
            mt.append(0.0)
    return str(int(max(mt) * 1000))


def report_module_mtime_cache_key() -> str:
    """
    返回本文件（report_cache_keys.py）的修改时间毫秒戳字符串，作为「报告代码版本」指纹。

    本包代码变更后应触发 Web 侧重新生成 HTML（与单文件版用 __file__ 同理）。
    """
    try:
        return str(int(os.path.getmtime(__file__) * 1000))
    except OSError:
        return "0"


def build_report_cache_key(extdata_dir: str | None = None) -> str:
    """
    拼接 `extdata_mtime | 本模块 mtime | REPORT_CACHE_MODULE_NAME`，供 Web 判断报告是否过期。

    参数:
        extdata_dir: 可选，指定扩展数据目录以计算第一段指纹。

    返回:
        用竖线分隔的三段字符串。
    """
    return f"{extdata_mtime_cache_key(extdata_dir)}|{report_module_mtime_cache_key()}|{REPORT_CACHE_MODULE_NAME}"


def preload_block_meta_cache() -> dict:
    """
    供 web_app 定时任务调用：预热 tdx_blocks 元数据 JSON 缓存，减少首屏构建耗时。

    返回:
        BoardRpsAnalysisService.preload_block_meta_cache() 的结果字典。
    """
    from RPS_FINAL_06.block_rps_analysis_service import BoardRpsAnalysisService

    cfg = RpsFinal06Config()
    biz = BoardRpsAnalysisService(cfg)
    return biz.preload_block_meta_cache()

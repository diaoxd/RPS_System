#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
板块 RPS 分析服务：扩展数据加载、分池、历史结构、入库 DataFrame 组装。
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
import time
from collections import defaultdict
from datetime import datetime

import numpy as np
import pandas as pd

from project_config import get_cfg

from RPS_FINAL_06.config import RpsFinal06Config
from RPS_FINAL_06.stock_rps_qfq_merge import (
    assemble_stock_daily_db_output,
    attach_merge_qfq_for_stock_daily,
    list_stock_rps_wide_columns,
)
from RPS_FINAL_06.tdx_export_date_parser import TdxExportDateParser


def normalize_board_code_for_db(code: object) -> str:
    """
    入库 / 联表用 **证券代码**（板块指数或个股）：6 位数字串。

    - 板块：与 ``board_rps_daily.board_code`` 一致。
    - 个股：与 ``stock_rps_daily.stock_code``、扩展数据 ``normalize_code`` 一致（勿存 ``600000.SH`` 等原始串）。

    通达信接口可能返回 ``880501.SH``、``600000.SH`` 等，此处取首段连续 6 位数字
    （与 ``normalize_code`` 算法一致，无实例缓存）。
    """
    if code is None:
        return ""
    try:
        if pd.isna(code):
            return ""
    except (TypeError, ValueError):
        pass
    s = str(code).strip()
    if not s:
        return ""
    s = s.upper()
    m = re.search(r"(\d{6})", s)
    if m:
        return m.group(1)
    if len(s) > 6:
        s = s[:6]
    return s.zfill(6)


class BoardRpsAnalysisService:
    """
    【作用】RPS 多周期报告的纯业务层：读通达信扩展数据、对齐板块名称、分池、生成前端与入库用 DataFrame。

    不负责 HTML/JS 拼接；入库存储由 BoardRpsSqlWriter / StockRpsSqlWriter 完成。

    典型流程：load_merged_rps → load_block_meta_for_codes → build_analysis_df →
    按 880/881 拆行业/概念 → prepare_historical_data / build_report_context。
    """

    BLOCK_DB_TYPE_LABEL = {"hy": "行业", "gn": "概念", "yjhy": "一级行业"}

    def __init__(self, config: RpsFinal06Config):
        """
        绑定运行时配置，并初始化板块代码规范化缓存与股票映射缓存。

        参数:
            config: RpsFinal06Config 实例（路径、max_days、block 缓存目录等）。
        """
        self.cfg = config
        # code 规范化结果缓存：同一个 code 在一次构建流程中只计算一次
        self._norm_cache = {}
        self._stock_mapping_cache = None

    def _workspace_tdx_ext_module(self):
        """
        从 workspace_root 动态加载 Tdx_ext_data_reader.py，确保使用工作区版本（含个股 API）。

        返回:
            已执行的模块对象，可调用 load_all_rps_merged / load_all_stock_rps_merged。
        """
        path = os.path.join(self.cfg.workspace_root, "Tdx_ext_data_reader.py")
        if not os.path.isfile(path):
            raise FileNotFoundError(f"未找到工作区扩展数据模块: {path}")
        spec = importlib.util.spec_from_file_location("tdx_ext_data_reader_workspace_06", path)
        if spec is None or spec.loader is None:
            raise ImportError(f"无法加载: {path}")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def load_merged_rps(self, base_dir=None) -> pd.DataFrame:
        """
        调用扩展数据模块读取板块 RPS 合并宽表，RPS 列已缩放到 0–100。

        参数:
            base_dir: 可选 extdata 根目录；默认取模块内 DEFAULT_EXTDATA_DIR。

        返回:
            至少含 code、date 及多周期 RPS 列的 DataFrame。
        """
        mod = self._workspace_tdx_ext_module()
        ext_dir = base_dir or getattr(mod, "DEFAULT_EXTDATA_DIR", None)
        return mod.load_all_rps_merged(base_dir=ext_dir, scale_0_100=True)

    def normalize_code(self, code) -> str:
        """
        统一板块代码格式，确保后续匹配稳定。

        处理规则：
        - 空值 -> ''
        - 非空转字符串并去空白
        - 超过 6 位只保留前 6 位
        - 不足 6 位左侧补 0
        """
        key = "" if pd.isna(code) else str(code)
        cached = self._norm_cache.get(key)
        if cached is not None:
            return cached

        norm = normalize_board_code_for_db(code)
        self._norm_cache[key] = norm
        return norm

    def classify_board_group(self, code: str, board_type: str = "") -> str:
        """
        按归一化后的 6 位板块代码前缀划分「行业 / 概念 / 其他」大类（与单文件版 rps_report_final_06 行为一致）。

        规则：880 开头 →「概念板块」；881 开头 →「行业板块」；其余 →「其他板块」（主报告不展示）。
        参数 board_type 当前未参与分支，仅为接口兼容保留。
        """
        c = self.normalize_code(code)
        if c.startswith("880"):
            return "概念板块"
        if c.startswith("881"):
            return "行业板块"
        return "其他板块"

    def resolve_block_db_path(self) -> str:
        """
        解析 tdx_blocks.db 路径（带优先级）；用于读取板块/股票名称映射。

        优先级：环境变量 TDX_BLOCKS_DB → 配置 paths.tdx_blocks_db →
        workflow/tdx_blocks.db → workspace_root/tdx_blocks.db；均不存在时返回 workflow 下默认路径。
        """
        env = os.environ.get("TDX_BLOCKS_DB", "").strip()
        cfg_db = get_cfg(self.cfg._cfg, "paths", "tdx_blocks_db", default="")

        for p in (env, cfg_db):
            if p and os.path.isfile(p):
                return p

        for p in (
            os.path.join(self.cfg.workflow_dir, "tdx_blocks.db"),
            os.path.join(self.cfg.workspace_root, "tdx_blocks.db"),
        ):
            if os.path.isfile(p):
                return p
        return os.path.join(self.cfg.workflow_dir, "tdx_blocks.db")

    def block_meta_cache_path(self, db_path: str) -> str:
        """
        生成 block 元数据缓存文件路径。

        设计思路：
        - 使用 db 文件 mtime 参与命名，库更新后自动使用新缓存文件。
        """
        try:
            mt_ms = int(os.path.getmtime(db_path) * 1000)
        except OSError:
            mt_ms = 0
        return os.path.join(self.cfg.cache_dir, f"block_meta_cache_{mt_ms}.json")

    def load_all_block_meta_from_db(self, db_path: str) -> dict:
        """
        全量读取 block 表并构建 code->name/type 映射。

        处理细节：
        - 代码归一化到 6 位
        - 同一 code 存在多条时保留最新 date
        - type 从 hy/gn/yjhy 映射为中文
        """
        from read_tdx_blocks import TdxBlockDb

        db = TdxBlockDb(db_path)
        try:
            df = db.get_blocks(block_type=None, as_dataframe=True)
        finally:
            db.close()

        if df is None or df.empty:
            return {}

        work = df.copy()
        work["_c"] = work["code"].apply(self.normalize_code)
        work = work.sort_values("date", ascending=False).drop_duplicates(subset=["_c"], keep="first")

        meta = {}
        for _, row in work.iterrows():
            c = row["_c"]
            if not c:
                continue
            name = str(row["name"]).strip() if pd.notna(row.get("name")) else c
            raw_t = str(row["type"]).strip() if pd.notna(row.get("type")) else ""
            meta[c] = {"name": name or c, "type": self.BLOCK_DB_TYPE_LABEL.get(raw_t, raw_t or "")}
        return meta

    def preload_block_meta_cache(self) -> dict:
        """
        主动预热 block 元数据缓存（供 web 定时预热调用）。

        返回：
        - dict，包含 cache_path / cached / count 等信息
        """
        db_path = self.resolve_block_db_path()
        if not os.path.isfile(db_path):
            raise FileNotFoundError(f"block 库不存在: {db_path}")

        cache_path = self.block_meta_cache_path(db_path)
        if os.path.isfile(cache_path):
            return {"cache_path": cache_path, "cached": True}

        meta = self.load_all_block_meta_from_db(db_path)
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False)
        return {"cache_path": cache_path, "cached": True, "count": len(meta)}

    def load_block_meta_for_codes(self, codes) -> tuple[dict, int]:
        """
        为 extdata 出现的代码加载名称映射（缓存优先）。

        参数：
        - codes: 代码序列（可重复）

        返回：
        - code_to_meta: dict，归一化 code -> name/type
        - n_hit_db: 命中数据库映射的数量
        """
        norm_set = set()
        for c in codes:
            n = self.normalize_code(c)
            if n:
                norm_set.add(n)
        norm_list = sorted(norm_set)
        if not norm_list:
            return {}, 0

        db_path = self.resolve_block_db_path()
        if not os.path.isfile(db_path):
            fallback = {c: {"name": c, "type": ""} for c in norm_list}
            return fallback, 0

        cache_path = self.block_meta_cache_path(db_path)
        if os.path.isfile(cache_path):
            try:
                with open(cache_path, "r", encoding="utf-8") as f:
                    all_meta = json.load(f)
            except Exception:
                all_meta = self.load_all_block_meta_from_db(db_path)
                with open(cache_path, "w", encoding="utf-8") as f:
                    json.dump(all_meta, f, ensure_ascii=False)
        else:
            all_meta = self.load_all_block_meta_from_db(db_path)
            with open(cache_path, "w", encoding="utf-8") as f:
                json.dump(all_meta, f, ensure_ascii=False)

        code_to_meta = {c: all_meta.get(c, {"name": c, "type": ""}) for c in norm_list}
        n_hit_db = sum(
            1
            for c in norm_list
            if c in all_meta and all_meta[c].get("name") and all_meta[c].get("name") != c
        )
        return code_to_meta, n_hit_db

    def build_analysis_df(self, merged_df: pd.DataFrame, code_to_meta: dict) -> pd.DataFrame:
        """
        将 ext 宽表和代码映射合并为分析长表。

        逻辑：
        - 仅保留映射中存在的 code
        - 仅保留最近 max_days 的日期
        - 每行转成: 代码/名称/类型/日期/RPS120/60/20/5
        """
        if merged_df is None or merged_df.empty or not code_to_meta:
            return pd.DataFrame()

        rps_cols = [c for c in ("RPS120", "RPS60", "RPS20", "RPS5") if c in merged_df.columns]
        if not rps_cols:
            return pd.DataFrame()

        work = merged_df.copy()
        work["_c"] = work["code"].apply(self.normalize_code)
        work = work[work["_c"].isin(code_to_meta)]
        if work.empty:
            return pd.DataFrame()

        all_dates = sorted(work["date"].unique())[-self.cfg.max_days :]
        work = work[work["date"].isin(all_dates)]

        rows = []
        for _, row in work.iterrows():
            c = row["_c"]
            d = int(row["date"]) if pd.notna(row["date"]) else None
            if d is None:
                continue
            meta = code_to_meta.get(c, {"name": c, "type": ""})

            item = {
                "代码": c,
                "名称": meta["name"],
                "类型": meta["type"],
                "日期": datetime.strptime(str(d), "%Y%m%d").date(),
            }
            for col in rps_cols:
                v = row[col] if col in row.index else None
                item[col] = None if pd.isna(v) else round(float(v), 1)

            if any(item.get(col) is not None for col in rps_cols):
                rows.append(item)

        return pd.DataFrame(rows)

    def identify_pools(self, day_df: pd.DataFrame) -> dict:
        """
        单日分池规则：核心/趋势/新生。

        返回：
        - dict: 板块名称 -> 池标签
        """
        core_cond = (
            (day_df["RPS120"] > 90)
            & (day_df["RPS60"] > 90)
            & (day_df["RPS20"] > 85)
            & (day_df["RPS5"] > 85)
        )
        new_cond = (day_df["RPS20"] > 90) & (day_df["RPS5"] > 95) & (day_df["RPS120"] < 80)
        trend_cond = (day_df["RPS60"] > 90) & (day_df["RPS20"] > 85)

        core_blocks = set(day_df[core_cond]["名称"])
        new_blocks = set(day_df[new_cond & ~core_cond]["名称"])
        trend_blocks = set(day_df[trend_cond & ~core_cond & ~new_cond]["名称"])

        m = {}
        for n in core_blocks:
            m[n] = "🔥核心"
        for n in trend_blocks:
            m[n] = "📈趋势"
        for n in new_blocks:
            m[n] = "🆕新生"
        return m

    def get_detailed_transitions(self, df_all: pd.DataFrame) -> dict:
        """
        计算最新两日的池子变动（新增/退出）。

        返回：
        - dict: {池标签: {'新增': [...], '退出': [...]}}
        """
        dates = sorted(df_all["日期"].unique())
        if len(dates) < 2:
            return {}

        latest_date, prev_date = dates[-1], dates[-2]
        latest_pools = self.identify_pools(df_all[df_all["日期"] == latest_date])
        prev_pools = self.identify_pools(df_all[df_all["日期"] == prev_date])

        all_names = set(latest_pools.keys()) | set(prev_pools.keys())
        result = {}
        for name in all_names:
            prev_tag = prev_pools.get(name)
            curr_tag = latest_pools.get(name)

            if curr_tag is not None:
                result.setdefault(curr_tag, {"新增": [], "退出": []})
                if prev_tag is None:
                    result[curr_tag]["新增"].append((name, "新晋"))
                elif prev_tag != curr_tag:
                    result[curr_tag]["新增"].append((name, f"来自{prev_tag}"))

            if prev_tag is not None:
                result.setdefault(prev_tag, {"新增": [], "退出": []})
                if curr_tag is None:
                    result[prev_tag]["退出"].append((name, "退出池子"))
                elif curr_tag != prev_tag:
                    result[prev_tag]["退出"].append((name, f"去向{curr_tag}"))

        return result

    def prepare_historical_data(self, df_all: pd.DataFrame) -> tuple[dict, list, dict, dict]:
        """
        将分析长表整理为前端渲染结构。

        输出：
        - blocks_by_tag: 每个池的板块历史数据
        - all_dates_str: 日期字符串数组
        - latest_pool_map: 最新日期分池映射
        - transitions: 最新两日池子变动
        """
        if df_all is None or df_all.empty:
            return {"🔥核心": [], "📈趋势": [], "🆕新生": []}, [], {}, {}

        all_dates = sorted(df_all["日期"].unique())
        all_dates_str = [d.strftime("%Y-%m-%d") for d in all_dates]

        pool_members_by_date = {}
        for d in all_dates:
            one_day = df_all[df_all["日期"] == d]
            pool_map = self.identify_pools(one_day)
            by_tag = defaultdict(set)
            for n, tag in pool_map.items():
                by_tag[tag].add(n)
            pool_members_by_date[d] = by_tag

        pool_blocks = defaultdict(set)
        for by_tag in pool_members_by_date.values():
            for tag, names in by_tag.items():
                pool_blocks[tag].update(names)

        # 名称 -> 板块代码（取每个名称最新一日，供前端 hover 拉成分股）
        name_to_code: dict[str, str] = {}
        if "代码" in df_all.columns and "名称" in df_all.columns:
            _last = df_all.sort_values("日期").drop_duplicates(subset=["名称"], keep="last")
            for _, r in _last.iterrows():
                name_to_code[str(r["名称"])] = self.normalize_code(r.get("代码", ""))

        block_avg_raw = defaultdict(dict)
        block_zts_raw = defaultdict(dict)   # 涨停家数（每板块每日）
        has_zts_col = "ZTS" in df_all.columns
        block_type = {}
        for n in set().union(*pool_blocks.values()):
            sub = df_all[df_all["名称"] == n].set_index("日期")
            if not sub.empty:
                block_type[n] = sub["类型"].iloc[0]
            for d in all_dates:
                ds = d.strftime("%Y-%m-%d")
                if d in sub.index:
                    row = sub.loc[d]
                    avg = (row["RPS5"] + row["RPS20"] + row["RPS60"] + row["RPS120"]) / 4.0
                    block_avg_raw[n][ds] = round(avg, 1)
                    if has_zts_col:
                        zts_v = row.get("ZTS")
                        block_zts_raw[n][ds] = int(zts_v) if (pd.notna(zts_v) and zts_v is not None) else 0
                else:
                    block_avg_raw[n][ds] = None
                    if has_zts_col:
                        block_zts_raw[n][ds] = 0

        blocks_by_tag = {}
        for tag, names in pool_blocks.items():
            blocks = []
            for n in names:
                avg_data = {}
                zts_data = {} if has_zts_col else None
                for d in all_dates:
                    ds = d.strftime("%Y-%m-%d")
                    belongs = (
                        d in pool_members_by_date
                        and tag in pool_members_by_date[d]
                        and n in pool_members_by_date[d][tag]
                    )
                    avg_data[ds] = block_avg_raw[n][ds] if belongs else None
                    if has_zts_col:
                        zts_data[ds] = block_zts_raw[n][ds] if belongs else 0
                block_obj = {
                    "name": n,
                    "type": block_type.get(n, ""),
                    "board_code": name_to_code.get(n, ""),
                    "avgData": avg_data,
                }
                if has_zts_col:
                    block_obj["ztsData"] = zts_data
                blocks.append(block_obj)
            blocks_by_tag[tag] = blocks

        latest_date = all_dates[-1]
        latest_pool_map = self.identify_pools(df_all[df_all["日期"] == latest_date])
        transitions = self.get_detailed_transitions(df_all)
        return blocks_by_tag, all_dates_str, latest_pool_map, transitions

    def build_report_context(self) -> dict:
        """
        组装报告所需完整上下文（应用层直接消费）。

        返回 context 字典，包含：
        - 行业/概念分组后的 blocks/date/transitions/latestMap
        - 默认展示日期范围
        - 原始合并长表（供图表生成）
        """
        t0 = time.perf_counter()
        t_prev = t0

        def _mark(stage: str):
            """打印当前构建阶段相对耗时与累计耗时（调试用）。"""
            nonlocal t_prev
            now = time.perf_counter()
            print(f"[TIMER][context] {stage}: +{now - t_prev:.3f}s (total {now - t0:.3f}s)")
            t_prev = now

        # 每轮构建前清空一次，避免缓存无限累积
        self._norm_cache.clear()
        merged_rps = self.load_merged_rps()
        _mark("load_merged_rps")
        if merged_rps is None or merged_rps.empty:
            raise RuntimeError("未读取到扩展数据，请检查 extdata 目录")

        code_to_meta, n_hit = self.load_block_meta_for_codes(merged_rps["code"].unique())
        _mark("load_block_meta_for_codes")
        analysis_df = self.build_analysis_df(merged_rps, code_to_meta)
        _mark("build_analysis_df")
        if analysis_df.empty:
            raise RuntimeError("扩展数据与 block 映射未对齐，无法生成分析表")

        analysis_df["板块大类"] = analysis_df.apply(
            lambda r: self.classify_board_group(r.get("代码", ""), r.get("类型", "")),
            axis=1,
        )
        _mark("classify_board_group_apply")
        industry_df = analysis_df[analysis_df["板块大类"] == "行业板块"].copy()
        concept_df = analysis_df[analysis_df["板块大类"] == "概念板块"].copy()
        _mark("split_industry_concept")

        def _top20_by_date(df_sub: pd.DataFrame) -> dict:
            """按交易日计算综合 RPS 均值前 20 名，供「前20」页签使用。"""
            out = {}
            if df_sub is None or df_sub.empty:
                return out
            for d in sorted(df_sub["日期"].unique()):
                one = df_sub[df_sub["日期"] == d].copy()
                if one.empty:
                    out[d.strftime("%Y-%m-%d")] = []
                    continue
                one["avg"] = (one["RPS5"] + one["RPS20"] + one["RPS60"] + one["RPS120"]) / 4.0
                one = one.sort_values("avg", ascending=False).head(20)
                out[d.strftime("%Y-%m-%d")] = [
                    {
                        "name": r["名称"],
                        "type": r["类型"],
                        "avg": round(float(r["avg"]), 1),
                        "board_code": self.normalize_code(r["代码"]) if "代码" in one.columns else "",
                    }
                    for _, r in one.iterrows()
                ]
            return out

        ind_blocks, ind_dates, ind_latest, ind_trans = self.prepare_historical_data(industry_df)
        _mark("prepare_historical_data_industry")
        con_blocks, con_dates, con_latest, con_trans = self.prepare_historical_data(concept_df)
        _mark("prepare_historical_data_concept")

        base_dates = ind_dates if ind_dates else con_dates
        if not base_dates:
            raise RuntimeError("行业和概念均无可用日期")
        default_end = base_dates[-1]
        default_start = base_dates[0] if len(base_dates) <= self.cfg.default_days else base_dates[-self.cfg.default_days]

        out = {
            "n_hit_db": n_hit,
            "analysis_df": analysis_df,
            "industry": {
                "blocks_by_tag": ind_blocks,
                "all_dates": ind_dates,
                "latest_pool_map": ind_latest,
                "transitions": ind_trans,
                "top20_by_date": _top20_by_date(industry_df),
            },
            "concept": {
                "blocks_by_tag": con_blocks,
                "all_dates": con_dates,
                "latest_pool_map": con_latest,
                "transitions": con_trans,
                "top20_by_date": _top20_by_date(concept_df),
            },
            "default_start": default_start,
            "default_end": default_end,
        }
        _mark("build_report_context_done")
        return out

    def build_board_daily_db_frame(self, context: dict) -> pd.DataFrame:
        """
        从 build_report_context 的 analysis_df 生成板块日频入库 DataFrame（列名与 board_rps_daily 一致）。

        仅保留行业/概念大类；按 trade_date+board_code 去重保留最后一条。

        参数:
            context: 含键 "analysis_df" 的报告上下文字典。

        返回:
            可交给 BoardRpsSqlWriter 的 DataFrame；无数据时为空表。
        """
        df = context.get("analysis_df")
        if df is None or df.empty:
            return pd.DataFrame()

        work = df.copy()
        if "板块大类" not in work.columns:
            work["板块大类"] = work.apply(
                lambda r: self.classify_board_group(r.get("代码", ""), r.get("类型", "")),
                axis=1,
            )
        work = work[work["板块大类"].isin(["行业板块", "概念板块"])].copy()
        if work.empty:
            return pd.DataFrame()

        def _pick_col(name: str):
            """若存在该 RPS 列则返回列，否则 None（兼容缺列扩展数据）。"""
            return work[name] if name in work.columns else None

        out = pd.DataFrame(
            {
                "trade_date": pd.to_datetime(work["日期"]).dt.date,
                "board_code": work["代码"].map(normalize_board_code_for_db),
                "board_name": work["名称"].astype(str),
                "board_group": work["板块大类"].astype(str),
                "board_type": work["类型"].astype(str),
                "rps5": _pick_col("RPS5"),
                "rps10": _pick_col("RPS10"),
                "rps20": _pick_col("RPS20"),
                "rps60": _pick_col("RPS60"),
                "rps120": _pick_col("RPS120"),
                "rps250": _pick_col("RPS250"),
                "zts": _pick_col("ZTS"),
            }
        )

        for c in ("rps5", "rps10", "rps20", "rps60", "rps120", "rps250"):
            if c in out.columns:
                out[c] = pd.to_numeric(out[c], errors="coerce")
        if "zts" in out.columns:
            out["zts"] = pd.to_numeric(out["zts"], errors="coerce").astype("Int64")

        out = out.drop_duplicates(subset=["trade_date", "board_code"], keep="last")
        return out

    def load_stock_name_map(self) -> dict:
        """
        从 block 库的 stock_industry 表读取股票代码→简称，按代码去重保留最新 date。

        返回:
            6 位归一化代码到简称字符串的 dict；库不存在或为空则返回 {}。
        """
        db_path = self.resolve_block_db_path()
        if not os.path.isfile(db_path):
            return {}

        from read_tdx_blocks import TdxBlockDb

        db = TdxBlockDb(db_path)
        try:
            df = db.get_stock_industry()
        finally:
            db.close()

        if df is None or df.empty:
            return {}

        work = df.copy()
        work["_c"] = work["code"].apply(self.normalize_code)
        work = work[work["_c"] != ""]
        if "date" in work.columns:
            work = work.sort_values("date", ascending=False)
        work = work.drop_duplicates(subset=["_c"], keep="first")

        out = {}
        for _, row in work.iterrows():
            c = row["_c"]
            raw = row.get("name")
            nm = str(raw).strip() if pd.notna(raw) else ""
            out[c] = nm if nm else c
        return out

    def _normalize_stock_code6(self, code: str) -> str:
        """
        将股票代码规整为 6 位数字串：取末 6 位数字或纯数字左补零；无法识别返回空串。

        用于解析 stock_code_name_mapping.csv 中的 stock_code 列。
        """
        s = "" if code is None else str(code).strip().upper()
        if not s:
            return ""
        if len(s) > 6 and s[-6:].isdigit():
            return s[-6:]
        if s.isdigit():
            return s.zfill(6)
        return ""

    def load_stock_code_name_mapping(self) -> dict:
        """
        读取配置的 stock_code_name_mapping.csv（多编码尝试），得到 6 位代码→中文名映射。

        结果缓存在实例上，避免重复 IO。
        """
        if self._stock_mapping_cache is not None:
            return self._stock_mapping_cache

        path = self.cfg.stock_code_name_mapping_csv
        out = {}
        if not os.path.isfile(path):
            self._stock_mapping_cache = out
            return out
        df = None
        last_err = None
        for enc in ("utf-8-sig", "utf-8", "gbk"):
            try:
                df = pd.read_csv(path, encoding=enc)
                break
            except Exception as e:
                last_err = e
        if df is None:
            print(f"[QFQ] 读取映射失败: {last_err}")
            self._stock_mapping_cache = out
            return out

        if {"stock_code", "stock_name"}.issubset(df.columns):
            for _, r in df.iterrows():
                c6 = self._normalize_stock_code6(r.get("stock_code"))
                if not c6:
                    continue
                nm = str(r.get("stock_name")).strip() if pd.notna(r.get("stock_name")) else ""
                if nm:
                    out[c6] = nm
        self._stock_mapping_cache = out
        return out

    def load_qfq_daily_metrics(self, target_codes: set[str], target_dates: set[int]) -> pd.DataFrame:
        """
        扫描通达信前复权导出目录（SH#/SZ#/BJ# 文件），提取指定股票与交易日的收盘价涨跌幅。

        参数:
            target_codes: 需要的 6 位股票代码集合。
            target_dates: 需要的交易日 YYYYMMDD 整数集合。

        返回:
            列含 code6、date、stock_name_qfq、pct_chg；无匹配文件时返回空 DataFrame。
        """
        src = self.cfg.tdx_day_export_dir
        if not os.path.isdir(src) or not target_codes or not target_dates:
            return pd.DataFrame()

        pat = re.compile(r"^(BJ|SH|SZ)#(\d{6})", re.IGNORECASE)
        mapping = self.load_stock_code_name_mapping()
        rows = []
        t0 = time.perf_counter()
        processed = 0
        td = target_dates

        for fn in os.listdir(src):
            m = pat.match(fn)
            if not m:
                continue
            code6 = m.group(2)
            if code6 not in target_codes:
                continue
            fp = os.path.join(src, fn)
            try:
                with open(fp, "r", encoding="gbk", errors="ignore") as f:
                    lines = [x.strip() for x in f if x.strip()]
            except Exception:
                continue
            if len(lines) < 3:
                continue

            first_parts = lines[0].split()
            fallback_name = first_parts[1].strip() if len(first_parts) >= 2 else code6
            stock_name = mapping.get(code6, fallback_name)

            d_ints: list[int] = []
            closes: list[float] = []
            for raw in lines[2:]:
                parts = [x.strip() for x in raw.split(",")]
                if len(parts) < 5:
                    continue
                di = TdxExportDateParser.parse_to_yyyymmdd_int(parts[0])
                if di is None:
                    continue
                try:
                    close = float(parts[4])
                except Exception:
                    continue
                d_ints.append(di)
                closes.append(close)

            if not d_ints:
                continue

            d_arr = np.asarray(d_ints, dtype=np.int64)
            c_arr = np.asarray(closes, dtype=np.float64)
            prev = np.empty_like(c_arr)
            prev[0] = np.nan
            prev[1:] = c_arr[:-1]
            with np.errstate(divide="ignore", invalid="ignore"):
                pct = np.where((prev == 0) | np.isnan(prev), 0.0, (c_arr - prev) / prev * 100.0)

            for i in range(len(d_arr)):
                d_int = int(d_arr[i])
                if d_int not in td:
                    continue
                rows.append(
                    {
                        "code6": code6,
                        "date": d_int,
                        "stock_name_qfq": stock_name,
                        "pct_chg": round(float(pct[i]), 2),
                    }
                )

            processed += 1
            if processed % 200 == 0:
                print(
                    f"[QFQ] 已处理前复权文件 {processed} 个，"
                    f"累计行 {len(rows)}，用时 {time.perf_counter() - t0:.1f}s …"
                )

        if processed:
            print(
                f"[QFQ] 前复权完成：文件 {processed} 个，输出行 {len(rows)}，"
                f"用时 {time.perf_counter() - t0:.1f}s"
            )

        if not rows:
            return pd.DataFrame()
        df = pd.DataFrame(rows)
        df = df.sort_values(["code6", "date"]).drop_duplicates(subset=["code6", "date"], keep="last")
        return df

    def build_stock_daily_db_frame(self) -> pd.DataFrame:
        """
        读取个股 RPS 合并宽表（含换手率），与前复权 OHLCV 合并后，输出 stock_rps_daily 入库形状 DataFrame。

        列含 trade_date、stock_code、stock_name、各 rps*、pct_chg、turnover_rate、qfq_open~qfq_close、volume、amount。

        返回:
            可交给 StockRpsSqlWriter 的 DataFrame；扩展数据缺失时为空表。
        """
        mod = self._workspace_tdx_ext_module()
        ext_dir = getattr(mod, "DEFAULT_EXTDATA_DIR", None)
        t_m = time.perf_counter()
        merged = mod.load_all_stock_rps_merged(base_dir=ext_dir, scale_0_100=True)
        print(
            f"[STOCK-DB] load_all_stock_rps_merged: {time.perf_counter() - t_m:.1f}s, 行数={0 if merged is None else len(merged)}"
        )
        if merged is None or merged.empty:
            return pd.DataFrame()

        rps_cols = list_stock_rps_wide_columns(merged)
        if not rps_cols:
            return pd.DataFrame()

        t_pipe = time.perf_counter()
        work = attach_merge_qfq_for_stock_daily(
            merged,
            normalize_code_fn=self.normalize_code,
            max_days=self.cfg.max_days,
            export_dir=self.cfg.tdx_day_export_dir,
            code_to_name=self.load_stock_code_name_mapping(),
        )
        print(
            f"[STOCK-DB] rps+换手率+前复权 合并: {time.perf_counter() - t_pipe:.1f}s, "
            f"股票数={work['_c'].nunique() if not work.empty else 0}, 行数={len(work)}"
        )
        if work.empty:
            return pd.DataFrame()

        name_map = self.load_stock_name_map()
        mapping_name_map = self.load_stock_code_name_mapping()

        t_asm = time.perf_counter()
        out = assemble_stock_daily_db_output(
            work,
            rps_cols,
            mapping_name_map=mapping_name_map,
            name_map=name_map,
        )
        print(f"[STOCK-DB] assemble output: {time.perf_counter() - t_asm:.1f}s, 行数={len(out)}")
        return out



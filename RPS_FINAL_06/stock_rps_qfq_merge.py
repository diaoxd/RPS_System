#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
个股 RPS 宽表与前复权导出 OHLCV 的合并（仅 DataFrame 层，不入库）。

通达信 1day 导出文本行格式（与「分析前复权日线.py」一致）::
    date, open, high, low, close, volume, amount  （逗号分隔，至少 7 列）

**RPS 宽表（多文件）为何用 outer：** extdata_5～8、10 各文件独立；同一 (code, date) 可能只出现在部分文件里。
若改成各文件 **inner**，则只保留「所有周期文件里都有该日」的键，更整齐但会丢掉只更新了部分扩展序号的行。

**RPS 与前复权合并：** 默认 ``left``（以 RPS 行为主，导出缺则前复权列为 NaN）。
若希望 **仅当扩展数据与导出都有同一 code+交易日** 才保留，设环境变量
``RPS_STOCK_QFQ_MERGE_HOW=inner``（见 ``stock_qfq_merge_how``）。
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd

from RPS_FINAL_06.tdx_export_date_parser import TdxExportDateParser

_FILENAME_PAT = re.compile(r"^(BJ|SH|SZ)#(\d{6})", re.IGNORECASE)

STOCK_RPS_COL_ORDER = ("RPS120", "RPS60", "RPS20", "RPS10", "RPS5")
STOCK_DB_QFQ_COLS = ("qfq_open", "qfq_high", "qfq_low", "qfq_close", "volume", "amount")


def stock_qfq_merge_how() -> str:
    """
    RPS 左表与前复权右表的 ``pandas.merge`` 方式。

    - ``left``（默认）：保留全部 RPS 行，导出无匹配时前复权/量额为 NaN。
    - ``inner``：仅保留 (_c, date_int) 在两边都存在的行（导出缺则整行不要）。

    环境变量 ``RPS_STOCK_QFQ_MERGE_HOW``：``left`` / ``inner``（亦可 ``outer`` / ``right``，一般不推荐）。
    """
    raw = (os.environ.get("RPS_STOCK_QFQ_MERGE_HOW", "") or "left").strip().lower()
    if raw in ("left", "inner", "outer", "right"):
        return raw
    return "left"


_RPS_WIDE_ORDER = ("RPS120", "RPS60", "RPS20", "RPS10", "RPS5")


def _dedupe_same_stock_same_day_after_normalize(work: pd.DataFrame) -> pd.DataFrame:
    """
    多文件 outer 合并按 **原始** ``code`` 键连接；不同 extdata 里同一证券可能写法不同
    （如 ``000001`` 与 ``1A0001``），归一成 ``_c`` 后会出现重复 ``(_c, date_int)``。
    若末尾再 ``drop_duplicates(..., keep='last')`` 可能误留「只有个别周期」的那一行。

    此处对同一 ``(_c, date_int)`` 只保留一行：**RPS 列非空个数最多**（若有换手列则再加分）。
    """
    if work.empty or "_c" not in work.columns or "date_int" not in work.columns:
        return work
    rps_cols = [c for c in STOCK_RPS_COL_ORDER if c in work.columns]
    if not rps_cols:
        return work.drop_duplicates(subset=["_c", "date_int"], keep="first")
    w = work.copy()
    score = w[rps_cols].notna().sum(axis=1)
    if "turnover_rate" in w.columns:
        score = score + w["turnover_rate"].notna().astype(int)
    w["_dup_score"] = score
    w = w.sort_values("_dup_score", ascending=False).drop_duplicates(
        subset=["_c", "date_int"], keep="first"
    )
    return w.drop(columns=["_dup_score"])


def attach_merge_keys_on_stock_rps_merged(
    merged: pd.DataFrame,
    normalize_code_fn: Callable[[Any], str],
    *,
    max_days: int = 500,
) -> pd.DataFrame:
    """
    将 ``load_all_stock_rps_merged`` 返回的宽表整理为可合并形态：增加 ``_c``、``date_int``，并按最近 ``max_days`` 个交易日裁剪。

    参数:
        merged: 含 ``code``、``date`` 及 RPS 列的宽表。
        normalize_code_fn: 与业务层 ``normalize_code`` 一致，将 code 规整为 6 位字符串。
        max_days: 保留最近若干个交易日（与入库逻辑一致，减少合并体量）。

    返回:
        新 DataFrame，含 ``_c``、``date_int`` 及原有 RPS 列；同一证券同一日仅一行（见 ``_dedupe_same_stock_same_day_after_normalize``）。
    """
    if merged is None or merged.empty:
        return pd.DataFrame()
    work = merged.copy()
    if "code" not in work.columns or "date" not in work.columns:
        raise ValueError("stock RPS 宽表必须包含列 code、date")
    _codes = work["code"]
    _uniq = _codes.unique()
    _norm_map = {u: normalize_code_fn(u) for u in _uniq}
    work["_c"] = _codes.map(_norm_map)
    work = work[work["_c"] != ""]
    work["date_int"] = pd.to_numeric(work["date"], errors="coerce")
    work = work.dropna(subset=["date_int"])
    work["date_int"] = work["date_int"].astype(np.int64)
    all_dates = sorted(work["date_int"].unique())[-max_days:]
    work = work[work["date_int"].isin(all_dates)]
    work = _dedupe_same_stock_same_day_after_normalize(work)
    return work


def load_qfq_ohlcv_long_from_export_dir(
    export_dir: str,
    target_codes: set[str],
    target_dates: set[int],
    *,
    code_to_name: dict[str, str] | None = None,
) -> pd.DataFrame:
    """
    扫描通达信前复权导出目录，按股票文件批量解析 OHLCV，输出长表（仅保留目标代码与目标日期）。

    列说明（便于与 RPS 宽表 merge）::
        code6, date, qfq_open, qfq_high, qfq_low, qfq_close, volume, amount,
        pct_chg, stock_name_qfq

    涨幅 ``pct_chg`` 与现版 ``load_qfq_daily_metrics`` 一致：按收盘价序列逐日相对昨收计算（%）。

    性能要点:
        - 按文件读取后在 numpy 上算涨跌幅，再按日期掩码过滤，避免对无关日行 Python 循环。
        - 各文件产出子 DataFrame，最后 ``pd.concat`` 一次，减少碎片分配。
    """
    if not export_dir or not os.path.isdir(export_dir) or not target_codes or not target_dates:
        return pd.DataFrame()

    td_arr = np.array(sorted(target_dates), dtype=np.int64)
    name_map = code_to_name or {}
    chunks: list[pd.DataFrame] = []
    t0 = time.perf_counter()
    processed = 0

    for fn in os.listdir(export_dir):
        m = _FILENAME_PAT.match(fn)
        if not m:
            continue
        code6 = m.group(2)
        if code6 not in target_codes:
            continue
        fp = os.path.join(export_dir, fn)
        try:
            with open(fp, "r", encoding="gbk", errors="ignore") as f:
                lines = [x.strip() for x in f if x.strip()]
        except OSError:
            continue
        if len(lines) < 3:
            continue

        first_parts = lines[0].split()
        fallback_name = first_parts[1].strip() if len(first_parts) >= 2 else code6
        stock_name = name_map.get(code6, fallback_name)

        d_ints: list[int] = []
        o_arr: list[float] = []
        h_arr: list[float] = []
        l_arr: list[float] = []
        c_arr: list[float] = []
        v_arr: list[float] = []
        a_arr: list[float] = []

        for raw in lines[2:]:
            parts = [x.strip() for x in raw.split(",")]
            if len(parts) < 7:
                continue
            di = TdxExportDateParser.parse_to_yyyymmdd_int(parts[0])
            if di is None:
                continue
            try:
                o = float(parts[1])
                h = float(parts[2])
                l_ = float(parts[3])
                c = float(parts[4])
                vol = float(parts[5])
                amt = float(parts[6])
            except (TypeError, ValueError):
                continue
            d_ints.append(di)
            o_arr.append(o)
            h_arr.append(h)
            l_arr.append(l_)
            c_arr.append(c)
            v_arr.append(vol)
            a_arr.append(amt)

        if not d_ints:
            continue

        d_np = np.asarray(d_ints, dtype=np.int64)
        c_np = np.asarray(c_arr, dtype=np.float64)
        prev = np.empty_like(c_np)
        prev[0] = np.nan
        prev[1:] = c_np[:-1]
        with np.errstate(divide="ignore", invalid="ignore"):
            pct = np.where((prev == 0) | np.isnan(prev), 0.0, (c_np - prev) / prev * 100.0)

        mask = np.isin(d_np, td_arr)
        if not np.any(mask):
            continue

        sub = pd.DataFrame(
            {
                "code6": code6,
                "date": d_np[mask],
                "qfq_open": np.asarray(o_arr, dtype=np.float64)[mask],
                "qfq_high": np.asarray(h_arr, dtype=np.float64)[mask],
                "qfq_low": np.asarray(l_arr, dtype=np.float64)[mask],
                "qfq_close": c_np[mask],
                "volume": np.asarray(v_arr, dtype=np.float64)[mask],
                "amount": np.asarray(a_arr, dtype=np.float64)[mask],
                "pct_chg": np.round(pct[mask], 2),
                "stock_name_qfq": stock_name,
            }
        )
        chunks.append(sub)
        processed += 1

    if not chunks:
        return pd.DataFrame()
    out = pd.concat(chunks, ignore_index=True)
    out = out.sort_values(["code6", "date"]).drop_duplicates(subset=["code6", "date"], keep="last")
    if processed:
        print(f"[QFQ-OHLCV] 前复权扩展: 文件 {processed} 个, 行数={len(out)}, 用时 {time.perf_counter() - t0:.1f}s")
    return out


def merge_stock_rps_with_qfq_ohlcv(
    stock_rps_with_keys: pd.DataFrame,
    qfq_ohlcv_long: pd.DataFrame,
    *,
    how: str = "left",
) -> pd.DataFrame:
    """
    将已带 ``_c``、``date_int`` 的个股 RPS 宽表与前复权长表按 (股票, 交易日) 合并。

    参数:
        stock_rps_with_keys: 通常由 ``attach_merge_keys_on_stock_rps_merged`` 得到，须含 ``_c``、``date_int`` 及 RPS* 等列。
        qfq_ohlcv_long: 须含 ``code6``、``date``（YYYYMMDD 整数）及
            ``qfq_open`` / ``qfq_high`` / ``qfq_low`` / ``qfq_close`` / ``volume`` / ``pct_chg``，
            可选 ``amount``、``stock_name_qfq``。
        how: 传入 ``pandas.merge`` 的合并方式，默认 ``left`` 保留全部 RPS 行。

    返回:
        合并后的 DataFrame；前复权列在右表无匹配时为 NaN。

    性能:
        单次 ``pd.merge``（哈希连接），复杂度约 O(n+m)；合并前对右表按键 ``drop_duplicates(keep='last')``。
    """
    if stock_rps_with_keys.empty:
        return stock_rps_with_keys.copy()
    left = stock_rps_with_keys
    if "_c" not in left.columns or "date_int" not in left.columns:
        raise ValueError("左表必须包含列 _c、date_int")
    if qfq_ohlcv_long.empty:
        if how == "inner":
            # inner 且无导出行：结果应为空（与 pd.merge 一致）
            return left.head(0).copy()
        out = left.copy()
        for c in (
            "qfq_open",
            "qfq_high",
            "qfq_low",
            "qfq_close",
            "volume",
            "amount",
            "pct_chg",
            "stock_name_qfq",
        ):
            if c not in out.columns:
                out[c] = np.nan
        return out

    if "code6" not in qfq_ohlcv_long.columns or "date" not in qfq_ohlcv_long.columns:
        raise ValueError("前复权表必须包含列 code6、date")

    right = qfq_ohlcv_long.rename(columns={"code6": "_c", "date": "date_int"})
    right["date_int"] = pd.to_numeric(right["date_int"], errors="coerce")
    right = right.dropna(subset=["_c", "date_int"])
    right["date_int"] = right["date_int"].astype(np.int64)
    right = right.drop_duplicates(subset=["_c", "date_int"], keep="last")

    merge_cols = ["_c", "date_int"]
    extra = [
        c
        for c in (
            "qfq_open",
            "qfq_high",
            "qfq_low",
            "qfq_close",
            "volume",
            "amount",
            "pct_chg",
            "stock_name_qfq",
        )
        if c in right.columns
    ]
    right = right[merge_cols + [c for c in extra if c not in merge_cols]]

    li = pd.to_numeric(left["date_int"], errors="coerce")
    if li.isna().any():
        left = left.copy()
        left["date_int"] = li.astype(np.int64)
    else:
        left = left.copy()
        left["date_int"] = left["date_int"].astype(np.int64)

    merged = left.merge(right, on=merge_cols, how=how, sort=False, copy=False)
    return merged


def list_stock_rps_wide_columns(merged: pd.DataFrame) -> list[str]:
    """宽表中实际存在的个股 RPS 列（有序）。"""
    return [c for c in STOCK_RPS_COL_ORDER if c in merged.columns]


def attach_merge_qfq_for_stock_daily(
    merged: pd.DataFrame,
    *,
    normalize_code_fn: Callable[[Any], str],
    max_days: int,
    export_dir: str,
    code_to_name: dict[str, str] | None = None,
    qfq_merge_how: str | None = None,
) -> pd.DataFrame:
    """
    个股 RPS 宽表 → 裁剪交易日 → 与通达信前复权导出长表合并。

    合并方式默认 ``left``；传入 ``qfq_merge_how`` 或环境变量 ``RPS_STOCK_QFQ_MERGE_HOW`` 可改为 ``inner``，
    仅保留 RPS 与导出同时存在 (_c, date_int) 的行。

    返回:
        含 ``_c``、``date_int``、RPS*、``turnover_rate``（若有）、``qfq_*`` / ``volume`` / ``amount`` / ``pct_chg`` 等；
        无 RPS 列或裁剪后为空时返回空表。
    """
    rps_cols = list_stock_rps_wide_columns(merged)
    if not rps_cols:
        return pd.DataFrame()

    left = attach_merge_keys_on_stock_rps_merged(merged, normalize_code_fn, max_days=max_days)
    if left.empty:
        return pd.DataFrame()

    target_codes = set(left["_c"].unique().tolist())
    target_dates = {int(x) for x in left["date_int"].unique()}

    qfq = load_qfq_ohlcv_long_from_export_dir(
        export_dir,
        target_codes,
        target_dates,
        code_to_name=code_to_name,
    )
    how = qfq_merge_how if qfq_merge_how in ("left", "inner", "outer", "right") else stock_qfq_merge_how()
    return merge_stock_rps_with_qfq_ohlcv(left, qfq, how=how)


def assemble_stock_daily_db_output(
    work: pd.DataFrame,
    rps_cols: list[str],
    *,
    mapping_name_map: dict[str, str],
    name_map: dict[str, str],
) -> pd.DataFrame:
    """
    将 merge 后的 ``work``（含 ``_c``、``date_int``）组装为入库用 DataFrame：
    ``trade_date``、``stock_code``、``stock_name``、各 ``rps*``、``pct_chg``、``turnover_rate``、前复权 OHLCV 等。
    """
    if work is None or work.empty:
        return pd.DataFrame()

    col_to_db = {
        "RPS5": "rps5",
        "RPS10": "rps10",
        "RPS20": "rps20",
        "RPS60": "rps60",
        "RPS120": "rps120",
    }

    turnover_col = None
    for c in ("turnover_rate", "turnover", "hsl", "hsl_rate", "换手率"):
        if c in work.columns:
            turnover_col = c
            break

    ts_qfq = work["stock_name_qfq"] if "stock_name_qfq" in work.columns else pd.Series(np.nan, index=work.index)
    qfq_str = ts_qfq.fillna("").astype(str).str.strip()
    layer2 = (
        work["_c"].map(mapping_name_map).combine_first(work["_c"].map(name_map)).fillna(work["_c"])
    )
    stock_name_arr = np.where(qfq_str != "", qfq_str, layer2.astype(str).values)

    trade_date = pd.to_datetime(work["date_int"].astype(str), format="%Y%m%d").dt.date

    out = pd.DataFrame(
        {
            "trade_date": trade_date,
            "stock_code": work["_c"].astype(str),
            "stock_name": stock_name_arr,
        }
    )
    for col in rps_cols:
        dbk = col_to_db.get(col)
        if not dbk:
            continue
        out[dbk] = pd.to_numeric(work[col], errors="coerce").round(1)
   
    if "pct_chg" in work.columns:
        out["pct_chg"] = pd.to_numeric(work["pct_chg"], errors="coerce").round(2)
    else:
        out["pct_chg"] = np.nan

    if turnover_col:
        out["turnover_rate"] = pd.to_numeric(work[turnover_col], errors="coerce").round(4)
    else:
        out["turnover_rate"] = np.nan

    for c in STOCK_DB_QFQ_COLS:
        if c in work.columns:
            v = pd.to_numeric(work[c], errors="coerce")
            if c in ("qfq_open", "qfq_high", "qfq_low", "qfq_close"):
                out[c] = v.round(4)
            else:
                out[c] = v
        else:
            out[c] = np.nan

    rps_db_cols = [col_to_db[c] for c in rps_cols if col_to_db.get(c)]
    keep = out[rps_db_cols].notna().any(axis=1)
    out = out.loc[keep].copy()

    num_cols = (
        "rps5",
        "rps10",
        "rps20",
        "rps60",
        "rps120",
        "pct_chg",
        "turnover_rate",
    ) + STOCK_DB_QFQ_COLS
    for x in num_cols:
        if x in out.columns:
            out[x] = pd.to_numeric(out[x], errors="coerce")

    out = out.drop_duplicates(subset=["trade_date", "stock_code"], keep="last")
    return out

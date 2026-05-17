#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
RPS 多周期分析报告 —— 07 模块（静态 07 页 + v01 动态复盘 API）

【静态 HTML】`RPS_多周期分析报告_07.html`
  在 **不修改** `rps_report_final_06.py` 的前提下，复用 06 的入库与图表逻辑，仅替换输出文件名与页内后处理。

【v01 动态报告】`reports/RPS_多周期分析报告_v01.html` 的后台计算 **全部在本文件**：
  - 从 SQL `board_rps_daily` 读取原始 rps5/rps20/rps60/rps120；
  - 使用 `BoardRpsAnalysisService.identify_pools` + `prepare_historical_data` 生成核心/趋势/新生池（规则与 06 一致）；
  - 任意日期区间复盘（不限于最近 30 天），缓存键随区间与表指纹变化。

【个股/成分股】涨幅与板块成分股联查仍在 `web_app.api_sector_stocks`（`stock_rps_daily` + `sector_stocks_daily`，
  无当日成分股快照时回退最近可用日）；`sector_stocks_daily.sector_code` 与 `board_rps_daily.board_code` 均为 6 位数字、无 `.SH/.SZ` 后缀；
  `sector_stocks_daily.trade_date` 为 A 股交易日（`resolve_sector_constituents_trade_date`），非拉取接口时的系统日；
  成分股入库默认仅保留 `hq_cache/tdxzs3.cfg` 中 hy+gn+yjhy 板块白名单（见 `read_tdx_blocks.load_rps_board_codes_from_tdxzs3`、配置 `sector_stocks_use_tdxzs3_whitelist`）。

运行静态 07：python rps_report_final_07.py
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from datetime import date, datetime
from typing import Any

import pandas as pd

import rps_report_final_06 as r6

from RPS_FINAL_06.block_rps_analysis_service import BoardRpsAnalysisService
from RPS_FINAL_06.board_rps_sql_writer import BoardRpsSqlWriter
from RPS_FINAL_06.config import RpsFinal06Config
from RPS_FINAL_06.multi_period_rps_report_page import MultiPeriodRpsReportPage

# ---------------------------------------------------------------------------
# v01 动态报告：board_rps_daily → 分池（与 06 相同阈值，见 identify_pools）
# ---------------------------------------------------------------------------

_CACHE: dict[str, Any] = {}


def _safe_ident(name: str, default: str) -> str:
    return name if re.match(r"^[A-Za-z0-9_]+$", (name or "").strip()) else default


def board_rps_table_fingerprint(cfg: RpsFinal06Config) -> str | None:
    """缓存失效指纹：行数 + 最新 trade_date + 最新 created_at。"""
    if not cfg.is_sqlserver_enabled():
        return None
    w = BoardRpsSqlWriter(cfg)
    t = _safe_ident(w.table_name, "board_rps_daily")
    sql = f"SELECT CAST(COUNT(*) AS VARCHAR(32)), CONVERT(VARCHAR(10), MAX(trade_date), 23), CONVERT(VARCHAR(30), MAX(created_at), 126) FROM dbo.{t}"
    try:
        import pyodbc

        with pyodbc.connect(w.conn_str) as conn:
            cur = conn.cursor()
            cur.execute(sql)
            row = cur.fetchone()
        if not row:
            return "0||"
        return "|".join(str(x) if x is not None else "" for x in row)
    except Exception:
        return None


def sql_date_bounds(cfg: RpsFinal06Config) -> tuple[date | None, date | None]:
    if not cfg.is_sqlserver_enabled():
        return None, None
    w = BoardRpsSqlWriter(cfg)
    t = _safe_ident(w.table_name, "board_rps_daily")
    sql = (
        f"SELECT MIN(trade_date), MAX(trade_date) FROM dbo.{t} "
        f"WHERE board_group IN (N'行业板块', N'概念板块')"
    )
    try:
        import pyodbc

        with pyodbc.connect(w.conn_str) as conn:
            cur = conn.cursor()
            cur.execute(sql)
            row = cur.fetchone()
        if not row or row[0] is None:
            return None, None
        return row[0], row[1]
    except Exception:
        return None, None


def snap_trade_date_on_or_before(cfg: RpsFinal06Config, d: date) -> date | None:
    """将日历日对齐为库内不晚于 d 的最近交易日（行业/概念有数据的日）。"""
    if not cfg.is_sqlserver_enabled():
        return None
    w = BoardRpsSqlWriter(cfg)
    t = _safe_ident(w.table_name, "board_rps_daily")
    sql = (
        f"SELECT MAX(trade_date) FROM dbo.{t} "
        f"WHERE board_group IN (N'行业板块', N'概念板块') AND trade_date <= ?"
    )
    try:
        import pyodbc

        with pyodbc.connect(w.conn_str) as conn:
            cur = conn.cursor()
            cur.execute(sql, d)
            row = cur.fetchone()
        if not row or row[0] is None:
            return None
        return row[0]
    except Exception:
        return None


def trade_date_window_ending_at(cfg: RpsFinal06Config, end: date, n: int) -> tuple[date | None, date | None]:
    """
    以 end 为结束日，向前取连续 n 个交易日（含 end）的起止日期。
    若历史不足 n 天，则取能取到的最早一日 ~ end。
    """
    if not cfg.is_sqlserver_enabled():
        return None, None
    w = BoardRpsSqlWriter(cfg)
    t = _safe_ident(w.table_name, "board_rps_daily")
    n = max(1, int(n))
    sql = f"""
SELECT MIN(dt), MAX(dt) FROM (
  SELECT TOP ({n}) trade_date AS dt
  FROM (
    SELECT DISTINCT trade_date FROM dbo.{t}
    WHERE board_group IN (N'行业板块', N'概念板块')
      AND trade_date <= ?
  ) d
  ORDER BY trade_date DESC
) x
"""
    try:
        import pyodbc

        with pyodbc.connect(w.conn_str) as conn:
            cur = conn.cursor()
            cur.execute(sql, end)
            row = cur.fetchone()
        if not row or row[0] is None:
            return None, None
        return row[0], row[1]
    except Exception:
        return None, None


def default_trade_date_window(cfg: RpsFinal06Config) -> tuple[date | None, date | None]:
    """库内最近 default_days 个交易日（与配置一致）。"""
    if not cfg.is_sqlserver_enabled():
        return None, None
    dmax = sql_date_bounds(cfg)[1]
    if dmax is None:
        return None, None
    return trade_date_window_ending_at(cfg, dmax, cfg.default_days)


def _load_board_rps_range_dataframe(cfg: RpsFinal06Config, start: date, end: date) -> pd.DataFrame:
    w = BoardRpsSqlWriter(cfg)
    t = _safe_ident(w.table_name, "board_rps_daily")
    base_cols = "trade_date, board_code, board_name, board_group, board_type, rps5, rps20, rps60, rps120"
    import pyodbc

    # 优先查带 zts 列，若表尚无该列则回退
    try:
        sql = f"SELECT {base_cols}, zts FROM dbo.{t} WHERE trade_date >= ? AND trade_date <= ? AND board_group IN (N'行业板块', N'概念板块')"
        with pyodbc.connect(w.conn_str) as conn:
            df = pd.read_sql(sql, conn, params=[start, end])
    except Exception:
        sql = f"SELECT {base_cols} FROM dbo.{t} WHERE trade_date >= ? AND trade_date <= ? AND board_group IN (N'行业板块', N'概念板块')"
        with pyodbc.connect(w.conn_str) as conn:
            df = pd.read_sql(sql, conn, params=[start, end])
    return df


def _to_analysis_df(df: pd.DataFrame, biz: BoardRpsAnalysisService) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()

    work = df.copy()
    work["代码"] = work["board_code"].map(biz.normalize_code)
    work["名称"] = work["board_name"].astype(str)
    work["类型"] = work["board_type"].fillna("").astype(str)
    work["日期"] = pd.to_datetime(work["trade_date"]).dt.date
    for col, src in [("RPS5", "rps5"), ("RPS20", "rps20"), ("RPS60", "rps60"), ("RPS120", "rps120")]:
        work[col] = pd.to_numeric(work[src], errors="coerce")
    if "zts" in work.columns:
        work["ZTS"] = pd.to_numeric(work["zts"], errors="coerce").astype("Int64")
    work["板块大类"] = work["board_group"].astype(str)
    drop_cols = ["trade_date", "board_code", "board_name", "board_group", "board_type", "rps5", "rps20", "rps60", "rps120"]
    if "zts" in work.columns:
        drop_cols.append("zts")
    work = work.drop(columns=drop_cols)
    work = work.dropna(subset=["RPS5", "RPS20", "RPS60", "RPS120"], how="all")
    return work


def _top20_by_date(df_sub: pd.DataFrame, biz: BoardRpsAnalysisService) -> dict:
    out: dict = {}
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
                "board_code": biz.normalize_code(r["代码"]) if "代码" in one.columns else "",
            }
            for _, r in one.iterrows()
        ]
    return out


def _side_to_api_dict(blocks_by_tag: dict, all_dates: list, transitions: dict, top20: dict) -> dict:
    return {
        "blocksCore": blocks_by_tag.get("🔥核心", []),
        "blocksTrend": blocks_by_tag.get("📈趋势", []),
        "blocksNew": blocks_by_tag.get("🆕新生", []),
        "allDates": all_dates,
        "transitions": transitions,
        "top20ByDate": top20,
    }


def build_v01_payload(cfg: RpsFinal06Config, start: date, end: date) -> dict:
    """
    从 board_rps_daily 拉取 [start,end] 原始 RPS，再经 prepare_historical_data 生成分池与表格数据。
    """
    if not cfg.is_sqlserver_enabled():
        return {"ok": False, "error": "未配置 SQL Server，无法从数据库加载板块 RPS。"}

    if start > end:
        return {"ok": False, "error": "起始日期不能晚于结束日期。"}

    biz = BoardRpsAnalysisService(cfg)
    raw = _load_board_rps_range_dataframe(cfg, start, end)
    if raw is None or raw.empty:
        return {
            "ok": False,
            "error": f"所选区间无板块 RPS 数据：{start.isoformat()} ~ {end.isoformat()}",
        }

    analysis = _to_analysis_df(raw, biz)
    if analysis.empty:
        return {"ok": False, "error": "区间内有效 RPS 行为空。"}

    industry_df = analysis[analysis["板块大类"] == "行业板块"].drop(columns=["板块大类"])
    concept_df = analysis[analysis["板块大类"] == "概念板块"].drop(columns=["板块大类"])

    ind_blocks, ind_dates, _, ind_trans = biz.prepare_historical_data(industry_df)
    con_blocks, con_dates, _, con_trans = biz.prepare_historical_data(concept_df)

    ind_top20 = _top20_by_date(industry_df, biz)
    con_top20 = _top20_by_date(concept_df, biz)

    ind_blocks = MultiPeriodRpsReportPage._inject_chart_file(ind_blocks)
    con_blocks = MultiPeriodRpsReportPage._inject_chart_file(con_blocks)
    ind_top20 = MultiPeriodRpsReportPage._inject_chart_file_top20(ind_top20)
    con_top20 = MultiPeriodRpsReportPage._inject_chart_file_top20(con_top20)

    base_dates = ind_dates if ind_dates else con_dates
    if not base_dates:
        return {"ok": False, "error": "行业与概念均无可用交易日。"}

    dd = cfg.default_days
    default_end = base_dates[-1]
    default_start = base_dates[0] if len(base_dates) <= dd else base_dates[-dd]

    board_data = {
        "industry": _side_to_api_dict(ind_blocks, ind_dates, ind_trans, ind_top20),
        "concept": _side_to_api_dict(con_blocks, con_dates, con_trans, con_top20),
    }

    return {
        "ok": True,
        "error": "",
        "default_days": dd,
        "default_start": default_start,
        "default_end": default_end,
        "query_start": start.isoformat(),
        "query_end": end.isoformat(),
        "boardData": board_data,
        "pool_rules": "核心/趋势/新生池由 rps5、rps20、rps60、rps120 按与 06 相同的 identify_pools 规则从库中原始值计算。",
    }


def _cache_file_path(cfg: RpsFinal06Config, key_hash: str) -> str:
    return os.path.join(cfg.cache_dir, f"report_v01_dynamic_{key_hash}.json")


def get_v01_payload_cached(cfg: RpsFinal06Config, start: date, end: date) -> tuple[dict, bool, str]:
    fp = board_rps_table_fingerprint(cfg) or "no_fp"
    h = hashlib.sha256(f"{fp}|{start.isoformat()}|{end.isoformat()}".encode("utf-8")).hexdigest()[:32]
    mem_key = f"{h}|{fp}"
    if mem_key in _CACHE:
        return _CACHE[mem_key], True, fp

    path = _cache_file_path(cfg, h)
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                wrap = json.load(f)
            if wrap.get("fp") == fp and isinstance(wrap.get("payload"), dict):
                _CACHE[mem_key] = wrap["payload"]
                return wrap["payload"], True, fp
        except Exception:
            pass

    payload = build_v01_payload(cfg, start, end)
    if payload.get("ok") and fp != "no_fp":
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"fp": fp, "payload": payload, "built_at": datetime.now().isoformat()}, f, ensure_ascii=False)
        except Exception:
            pass
    _CACHE[mem_key] = payload
    return payload, False, fp


def invalidate_v01_memory_cache() -> None:
    _CACHE.clear()


def build_v01_meta_dict(cfg: RpsFinal06Config) -> dict:
    if not cfg.is_sqlserver_enabled():
        return {
            "ok": False,
            "error": "未配置 SQL Server",
            "min_date": None,
            "max_date": None,
            "suggested_start": None,
            "suggested_end": None,
            "default_days": cfg.default_days,
            "fingerprint": None,
        }
    dmin, dmax = sql_date_bounds(cfg)
    ds, de = default_trade_date_window(cfg)
    fp = board_rps_table_fingerprint(cfg)
    return {
        "ok": True,
        "error": "",
        "min_date": dmin.isoformat() if dmin else None,
        "max_date": dmax.isoformat() if dmax else None,
        "suggested_start": ds.isoformat() if ds else None,
        "suggested_end": de.isoformat() if de else None,
        "default_days": cfg.default_days,
        "fingerprint": fp,
    }


def build_v01_suggest_range_dict(cfg: RpsFinal06Config, end_raw: date, window: int | None = None) -> dict:
    """
    仅根据结束日，计算向前 window 个交易日（默认 default_days）的起止，用于前端改结束日后自动对齐开始日。
    """
    win = max(1, int(window if window is not None else cfg.default_days))
    if not cfg.is_sqlserver_enabled():
        return {"ok": False, "error": "未配置 SQL Server", "start": None, "end": None, "window": win}
    end_snap = snap_trade_date_on_or_before(cfg, end_raw)
    if end_snap is None:
        return {
            "ok": False,
            "error": f"结束日 {end_raw.isoformat()} 在库中无可用交易日（行业/概念）。",
            "start": None,
            "end": None,
            "window": win,
        }
    a, b = trade_date_window_ending_at(cfg, end_snap, win)
    if not a or not b:
        return {"ok": False, "error": "无法计算交易日窗口。", "start": None, "end": None, "window": win}
    return {
        "ok": True,
        "error": "",
        "start": a.isoformat(),
        "end": b.isoformat(),
        "end_calendar": end_raw.isoformat(),
        "end_snapped": end_snap.isoformat() if end_snap != end_raw else None,
        "window": win,
    }


def get_v01_payload_for_request(
    cfg: RpsFinal06Config,
    start: date | None,
    end: date | None,
    window: int | None = None,
) -> tuple[dict, bool, str]:
    """
    - start、end 皆空：库内最近 default_days 个交易日；
    - 仅 end：以 end（对齐交易日）为结束，向前 window 个交易日为区间；
    - start、end 皆有：按该闭区间拉数（可长于 30 天，便于复盘）。
    """
    win = window if window is not None else cfg.default_days
    win = max(1, int(win))

    if start is None and end is None:
        a, b = default_trade_date_window(cfg)
        if not a or not b:
            return (
                {"ok": False, "error": "数据库中无可用板块 RPS 交易日，请先入库。"},
                False,
                board_rps_table_fingerprint(cfg) or "no_fp",
            )
        return get_v01_payload_cached(cfg, a, b)

    if start is not None and end is not None:
        if start > end:
            return (
                {"ok": False, "error": "起始日期不能晚于结束日期。"},
                False,
                board_rps_table_fingerprint(cfg) or "no_fp",
            )
        return get_v01_payload_cached(cfg, start, end)

    if start is None and end is not None:
        end_snap = snap_trade_date_on_or_before(cfg, end)
        if end_snap is None:
            return (
                {"ok": False, "error": f"结束日 {end.isoformat()} 在库中无可用交易日。"},
                False,
                board_rps_table_fingerprint(cfg) or "no_fp",
            )
        a, b = trade_date_window_ending_at(cfg, end_snap, win)
        if not a or not b:
            return (
                {"ok": False, "error": "无法根据结束日计算交易日窗口。"},
                False,
                board_rps_table_fingerprint(cfg) or "no_fp",
            )
        return get_v01_payload_cached(cfg, a, b)

    return (
        {"ok": False, "error": "请提供 end（可单独提供），或同时提供 start 与 end，或两者皆省略。"},
        False,
        board_rps_table_fingerprint(cfg) or "no_fp",
    )


# ---------------------------------------------------------------------------
# 静态 07 HTML：在 06 输出上后处理
# ---------------------------------------------------------------------------

OUTPUT_HTML_FILENAME = "RPS_多周期分析报告_07.html"

_HTML_SNAP_HINT_BLOCK_06 = """        if (snap) {
          if (cellTd && snap !== cellTd.slice(0, 10)) {
            parts.push('成分股快照：' + snap + '（单元格日 ' + cellTd.slice(0, 10) + ' 无入库记录，已用最近快照）');
          } else {
            parts.push('成分股快照：' + snap);
          }
        }"""

_HTML_SNAP_HINT_BLOCK_07 = """        if (snap) {
          const cell0 = cellTd ? cellTd.slice(0, 10) : '';
          const snap0 = String(snap).slice(0, 10);
          const todayLocal = (function() {
            const d = new Date();
            return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
          })();
          if (cell0 && snap0 !== cell0) {
            if (snap0 === todayLocal) {
              parts.push('成分股快照：' + snap0 + '（优先今日入库；单元格交易日 ' + cell0 + '，行业成分不常变时列表取较新快照）');
            } else {
              parts.push('成分股快照：' + snap0 + '（单元格日 ' + cell0 + ' 无记录，已用最近可用快照）');
            }
          } else {
            parts.push('成分股快照：' + snap0);
          }
        }"""


def _patch_report_html_v07(html: str) -> str:
    html = html.replace(
        "<title>RPS多周期分析报告（通达信数据）06</title>",
        "<title>RPS多周期分析报告（通达信数据）07</title>",
        1,
    )
    html = html.replace(
        "<h1>📊 RPS多周期分析报告（行业/概念分开）</h1>",
        "<h1>📊 RPS多周期分析报告 07（行业/概念分开）</h1>",
        1,
    )
    if _HTML_SNAP_HINT_BLOCK_06 in html:
        html = html.replace(_HTML_SNAP_HINT_BLOCK_06, _HTML_SNAP_HINT_BLOCK_07, 1)
    return html


class 多周期报告配置_07(r6.多周期报告配置):
    def __init__(self) -> None:
        super().__init__()
        self.output_filename = OUTPUT_HTML_FILENAME


class 多周期Rps报告页面_07(r6.多周期Rps报告页面):
    @staticmethod
    def build_report_html(context: dict, default_days: int) -> str:
        html = r6.多周期Rps报告页面.build_report_html(context, default_days)
        return _patch_report_html_v07(html)


class 多周期Rps报告任务_07:
    def __init__(self) -> None:
        self.config = 多周期报告配置_07()
        self.biz = r6.板块Rps分析服务(self.config)
        self.chart = r6.板块Rps走势图导出(self.config)
        self.view = 多周期Rps报告页面_07()

    def run(self) -> None:
        from RPS_FINAL_06.console_hints import print_run06_preparation_hints

        print_run06_preparation_hints()
        print()

        t0 = time.perf_counter()
        t_prev = t0

        def _mark(stage: str) -> None:
            nonlocal t_prev
            now = time.perf_counter()
            print(f"[TIMER][run07] {stage}: +{now - t_prev:.3f}s (total {now - t0:.3f}s)")
            t_prev = now

        print("=" * 60)
        print("RPS多周期分析报告（07：基于 06 逻辑，独立 HTML 输出）")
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
                w_board = r6.板块Rps数据库写入(self.config)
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
                w_stock = r6.个股Rps数据库写入(self.config)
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
                    sec_ok, sec_inserted = r6.板块成分股每日入库服务(self.config).run()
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
        print(f"[TIMER][run07] total_elapsed: {time.perf_counter() - t0:.3f}s")


def main() -> None:
    多周期Rps报告任务_07().run()


def preload_block_meta_cache():
    return r6.preload_block_meta_cache()


def build_core_rank_stats(cfg: RpsFinal06Config, start: date, end: date, board_group: str, pool: str = "core") -> list:
    """统计每个板块在日期区间内进入指定池的次数，按次数降序返回。

    pool: "core" 核心池 / "trend" 趋势池 / "all" 核心∪趋势
    board_group: "industry" / "concept" / "all"
    """
    from RPS_FINAL_06.block_rps_analysis_service import BoardRpsAnalysisService

    df = _load_board_rps_range_dataframe(cfg, start, end)
    if df is None or df.empty:
        return []

    # 板块大类过滤
    group_map = {"industry": "行业板块", "concept": "概念板块"}
    if board_group in group_map:
        df = df[df["board_group"] == group_map[board_group]].copy()
    # board_group == "all" → 不过滤，保留全部
    if df.empty:
        return []

    # 规范代码
    biz = BoardRpsAnalysisService(cfg)
    df["code"] = df["board_code"].apply(biz.normalize_code)

    rps120 = pd.to_numeric(df["rps120"], errors="coerce")
    rps60 = pd.to_numeric(df["rps60"], errors="coerce")
    rps20 = pd.to_numeric(df["rps20"], errors="coerce")
    rps5 = pd.to_numeric(df["rps5"], errors="coerce")

    core_mask = (rps120 > 90) & (rps60 > 90) & (rps20 > 85) & (rps5 > 85)
    trend_mask = (rps60 > 90) & (rps20 > 85)

    if pool == "core":
        mask = core_mask
    elif pool == "trend":
        mask = trend_mask
    else:  # "all" → 核心 ∪ 趋势
        mask = core_mask | trend_mask

    matched = df[mask]
    if matched.empty:
        return []

    counts = matched.groupby(["code", "board_name"]).size().reset_index(name="count")
    counts = counts.sort_values("count", ascending=False)

    return [
        {
            "code": row["code"],
            "name": row["board_name"],
            "count": int(row["count"]),
        }
        for _, row in counts.iterrows()
    ]


REPORT_CACHE_MODULE_NAME = "rps_report_final_07"


def report_module_mtime_cache_key() -> str:
    try:
        return str(int(os.path.getmtime(__file__) * 1000))
    except OSError:
        return "0"


def build_report_cache_key(extdata_dir: str | None = None) -> str:
    return f"{r6.extdata_mtime_cache_key(extdata_dir)}|{report_module_mtime_cache_key()}|{REPORT_CACHE_MODULE_NAME}"


run_incremental_ingest = r6.run_incremental_ingest


if __name__ == "__main__":
    main()

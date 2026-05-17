#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""个股日频 RPS 写入 SQL Server。"""

from __future__ import annotations

import itertools
import os
import time
from datetime import date, datetime

import numpy as np
import pandas as pd

from RPS_FINAL_06.board_rps_sql_writer import BoardRpsSqlWriter
from RPS_FINAL_06.config import RpsFinal06Config


def stock_rps_executemany_batch_size() -> int:
    """
    pyodbc executemany 每批行数。默认 40000（与 rps_report_final_06 历史行为一致）。

    环境变量 ``RPS_STOCK_INSERT_BATCH_SIZE`` 可覆盖（建议 5000～50000，过小则往返多，过大则单批内存高）。
    """
    raw = os.environ.get("RPS_STOCK_INSERT_BATCH_SIZE", "").strip()
    if raw.isdigit():
        return max(500, int(raw))
    return 40000


class StockRpsSqlWriter:
    """
    【作用】把个股维度的日频 RPS、涨跌幅、换手率等写入 SQL Server（stock_rps_daily 或可配置表）。

    支持全量区间内删除后重写，以及仅插入尚不存在 (trade_date, stock_code) 的增量模式。
    """

    def __init__(self, cfg: RpsFinal06Config):
        """
        使用配置中的 SQL 账号与个股表名初始化连接串与 ODBC 驱动。

        参数:
            cfg: 运行时配置（含 sqlserver_stock_table 等）。
        """
        self.cfg = cfg
        self.driver = BoardRpsSqlWriter.detect_odbc_driver()
        self.table_name = cfg.sqlserver_stock_table
        self.conn_str = (
            f"DRIVER={{{self.driver}}};"
            f"SERVER={cfg.sqlserver_host};"
            f"DATABASE={cfg.sqlserver_db};"
            f"UID={cfg.sqlserver_user};"
            f"PWD={cfg.sqlserver_password};"
            "Encrypt=No;"
            "TrustServerCertificate=Yes;"
        )

    def write_stock_daily_rps(self, df: pd.DataFrame) -> int:
        """
        建表（若缺列则 ALTER）、删除 df 日期范围内的旧数据，再分批 executemany 插入。

        参数:
            df: 含 trade_date、stock_code、各周期 rps、pct_chg、turnover_rate 等列。

        返回:
            写入行数；空表返回 0。
        """
        if df is None or df.empty:
            return 0

        import pyodbc

        tn = self.table_name
        create_sql = f"""
IF OBJECT_ID(N'dbo.{tn}', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.{tn} (
        id BIGINT IDENTITY(1,1) PRIMARY KEY,
        trade_date DATE NOT NULL,
        stock_code NVARCHAR(16) NOT NULL,
        stock_name NVARCHAR(64) NULL,
        rps5 FLOAT NULL,
        rps10 FLOAT NULL,
        rps20 FLOAT NULL,
        rps60 FLOAT NULL,
        rps120 FLOAT NULL,
        pct_chg FLOAT NULL,
        turnover_rate FLOAT NULL,
        qfq_open FLOAT NULL,
        qfq_high FLOAT NULL,
        qfq_low FLOAT NULL,
        qfq_close FLOAT NULL,
        volume FLOAT NULL,
        amount FLOAT NULL,
        created_at DATETIME NOT NULL DEFAULT(GETDATE())
    );
    CREATE INDEX IX_{tn}_date_code ON dbo.{tn}(trade_date, stock_code);
END
IF COL_LENGTH(N'dbo.{tn}', N'rps10') IS NULL
BEGIN
    ALTER TABLE dbo.{tn} ADD rps10 FLOAT NULL;
END
IF COL_LENGTH(N'dbo.{tn}', N'pct_chg') IS NULL
BEGIN
    ALTER TABLE dbo.{tn} ADD pct_chg FLOAT NULL;
END
IF COL_LENGTH(N'dbo.{tn}', N'turnover_rate') IS NULL
BEGIN
    ALTER TABLE dbo.{tn} ADD turnover_rate FLOAT NULL;
END
IF COL_LENGTH(N'dbo.{tn}', N'qfq_open') IS NULL
BEGIN
    ALTER TABLE dbo.{tn} ADD qfq_open FLOAT NULL;
END
IF COL_LENGTH(N'dbo.{tn}', N'qfq_high') IS NULL
BEGIN
    ALTER TABLE dbo.{tn} ADD qfq_high FLOAT NULL;
END
IF COL_LENGTH(N'dbo.{tn}', N'qfq_low') IS NULL
BEGIN
    ALTER TABLE dbo.{tn} ADD qfq_low FLOAT NULL;
END
IF COL_LENGTH(N'dbo.{tn}', N'qfq_close') IS NULL
BEGIN
    ALTER TABLE dbo.{tn} ADD qfq_close FLOAT NULL;
END
IF COL_LENGTH(N'dbo.{tn}', N'volume') IS NULL
BEGIN
    ALTER TABLE dbo.{tn} ADD volume FLOAT NULL;
END
IF COL_LENGTH(N'dbo.{tn}', N'amount') IS NULL
BEGIN
    ALTER TABLE dbo.{tn} ADD amount FLOAT NULL;
END
"""

        delete_sql = f"DELETE FROM dbo.{tn} WHERE trade_date >= ? AND trade_date <= ?"
        insert_sql = f"""
INSERT INTO dbo.{tn}
(trade_date, stock_code, stock_name, rps5, rps10, rps20, rps60, rps120, pct_chg, turnover_rate,
 qfq_open, qfq_high, qfq_low, qfq_close, volume, amount, created_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""

        min_d = df["trade_date"].min()
        max_d = df["trade_date"].max()

        def _nullable_float_col(series: pd.Series) -> np.ndarray:
            """转为 object 数组：非有限值 -> None，供 pyodbc 写 NULL。"""
            x = pd.to_numeric(series, errors="coerce").to_numpy(dtype=np.float64)
            out = np.empty(len(x), dtype=object)
            m = np.isfinite(x)
            out[~m] = None
            out[m] = x[m]
            return out

        def _nullable_name_col(series: pd.Series) -> list:
            """将名称列转为 Python 列表，缺失/空串转为 None，供 pyodbc 写 NULL。"""
            if series is None or len(series) == 0:
                return []
            out = []
            for v in series.values:
                if v is None or (isinstance(v, float) and np.isnan(v)):
                    out.append(None)
                elif pd.isna(v):
                    out.append(None)
                else:
                    s = str(v).strip()
                    out.append(s if s else None)
            return out

        t_rows = time.perf_counter()
        n = len(df)
        td_col = df["trade_date"]
        if pd.api.types.is_datetime64_any_dtype(td_col):
            trade_dates = list(td_col.dt.date)
        else:
            trade_dates = td_col.tolist()

        sc_col = df["stock_code"].astype(str).str.strip()
        stock_codes = sc_col.tolist()

        if "stock_name" in df.columns:
            names = _nullable_name_col(df["stock_name"])
        else:
            names = [None] * n

        r5 = _nullable_float_col(df["rps5"]) if "rps5" in df.columns else np.full(n, None, dtype=object)
        r10 = _nullable_float_col(df["rps10"]) if "rps10" in df.columns else np.full(n, None, dtype=object)
        r20 = _nullable_float_col(df["rps20"]) if "rps20" in df.columns else np.full(n, None, dtype=object)
        r60 = _nullable_float_col(df["rps60"]) if "rps60" in df.columns else np.full(n, None, dtype=object)
        r120 = _nullable_float_col(df["rps120"]) if "rps120" in df.columns else np.full(n, None, dtype=object)
        pct = _nullable_float_col(df["pct_chg"]) if "pct_chg" in df.columns else np.full(n, None, dtype=object)
        turn = _nullable_float_col(df["turnover_rate"]) if "turnover_rate" in df.columns else np.full(n, None, dtype=object)
        qo = _nullable_float_col(df["qfq_open"]) if "qfq_open" in df.columns else np.full(n, None, dtype=object)
        qh = _nullable_float_col(df["qfq_high"]) if "qfq_high" in df.columns else np.full(n, None, dtype=object)
        ql = _nullable_float_col(df["qfq_low"]) if "qfq_low" in df.columns else np.full(n, None, dtype=object)
        qc = _nullable_float_col(df["qfq_close"]) if "qfq_close" in df.columns else np.full(n, None, dtype=object)
        vol = _nullable_float_col(df["volume"]) if "volume" in df.columns else np.full(n, None, dtype=object)
        amt = _nullable_float_col(df["amount"]) if "amount" in df.columns else np.full(n, None, dtype=object)

        now_ts = datetime.now()
        print(f"[DB] 个股列向量化准备: {time.perf_counter() - t_rows:.2f}s, {n} 行（分批 zip，不一次性物化全表）")

        batch_size = stock_rps_executemany_batch_size()
        t_db = time.perf_counter()
        with pyodbc.connect(self.conn_str) as conn:
            cursor = conn.cursor()
            cursor.execute(create_sql)
            cursor.execute(delete_sql, min_d, max_d)
            cursor.fast_executemany = True
            for start in range(0, n, batch_size):
                end = min(start + batch_size, n)
                chunk = list(
                    zip(
                        trade_dates[start:end],
                        stock_codes[start:end],
                        names[start:end],
                        r5[start:end],
                        r10[start:end],
                        r20[start:end],
                        r60[start:end],
                        r120[start:end],
                        pct[start:end],
                        turn[start:end],
                        qo[start:end],
                        qh[start:end],
                        ql[start:end],
                        qc[start:end],
                        vol[start:end],
                        amt[start:end],
                        itertools.repeat(now_ts, end - start),
                    )
                )
                cursor.executemany(insert_sql, chunk)
            conn.commit()
        print(f"[DB] 个股 executemany({batch_size}/批): {time.perf_counter() - t_db:.2f}s")
        return n

    def write_stock_daily_rps_incremental(self, df: pd.DataFrame) -> int:
        """
        将候选行写入临时表后，用 NOT EXISTS 仅插入目标表中尚不存在的 (trade_date, stock_code)。

        参数:
            df: 与全量写入相同列结构的个股日频表。

        返回:
            实际新增行数（@@ROWCOUNT）；输入为空时返回 0。
        """
        if df is None or df.empty:
            print("[INC][个股] 输入为空，跳过。")
            return 0

        import pyodbc

        tn = self.table_name
        create_sql = f"""
IF OBJECT_ID(N'dbo.{tn}', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.{tn} (
        id BIGINT IDENTITY(1,1) PRIMARY KEY,
        trade_date DATE NOT NULL,
        stock_code NVARCHAR(16) NOT NULL,
        stock_name NVARCHAR(64) NULL,
        rps5 FLOAT NULL,
        rps10 FLOAT NULL,
        rps20 FLOAT NULL,
        rps60 FLOAT NULL,
        rps120 FLOAT NULL,
        pct_chg FLOAT NULL,
        turnover_rate FLOAT NULL,
        qfq_open FLOAT NULL,
        qfq_high FLOAT NULL,
        qfq_low FLOAT NULL,
        qfq_close FLOAT NULL,
        volume FLOAT NULL,
        amount FLOAT NULL,
        created_at DATETIME NOT NULL DEFAULT(GETDATE())
    );
    CREATE INDEX IX_{tn}_date_code ON dbo.{tn}(trade_date, stock_code);
END
IF COL_LENGTH(N'dbo.{tn}', N'rps10') IS NULL
BEGIN
    ALTER TABLE dbo.{tn} ADD rps10 FLOAT NULL;
END
IF COL_LENGTH(N'dbo.{tn}', N'pct_chg') IS NULL
BEGIN
    ALTER TABLE dbo.{tn} ADD pct_chg FLOAT NULL;
END
IF COL_LENGTH(N'dbo.{tn}', N'turnover_rate') IS NULL
BEGIN
    ALTER TABLE dbo.{tn} ADD turnover_rate FLOAT NULL;
END
IF COL_LENGTH(N'dbo.{tn}', N'qfq_open') IS NULL
BEGIN
    ALTER TABLE dbo.{tn} ADD qfq_open FLOAT NULL;
END
IF COL_LENGTH(N'dbo.{tn}', N'qfq_high') IS NULL
BEGIN
    ALTER TABLE dbo.{tn} ADD qfq_high FLOAT NULL;
END
IF COL_LENGTH(N'dbo.{tn}', N'qfq_low') IS NULL
BEGIN
    ALTER TABLE dbo.{tn} ADD qfq_low FLOAT NULL;
END
IF COL_LENGTH(N'dbo.{tn}', N'qfq_close') IS NULL
BEGIN
    ALTER TABLE dbo.{tn} ADD qfq_close FLOAT NULL;
END
IF COL_LENGTH(N'dbo.{tn}', N'volume') IS NULL
BEGIN
    ALTER TABLE dbo.{tn} ADD volume FLOAT NULL;
END
IF COL_LENGTH(N'dbo.{tn}', N'amount') IS NULL
BEGIN
    ALTER TABLE dbo.{tn} ADD amount FLOAT NULL;
END
"""
        create_tmp_sql = """
IF OBJECT_ID('tempdb..#tmp_stock_rps_inc') IS NOT NULL DROP TABLE #tmp_stock_rps_inc;
CREATE TABLE #tmp_stock_rps_inc (
    trade_date DATE NOT NULL,
    stock_code NVARCHAR(16) NOT NULL,
    stock_name NVARCHAR(64) NULL,
    rps5 FLOAT NULL,
    rps10 FLOAT NULL,
    rps20 FLOAT NULL,
    rps60 FLOAT NULL,
    rps120 FLOAT NULL,
    pct_chg FLOAT NULL,
    turnover_rate FLOAT NULL,
    qfq_open FLOAT NULL,
    qfq_high FLOAT NULL,
    qfq_low FLOAT NULL,
    qfq_close FLOAT NULL,
    volume FLOAT NULL,
    amount FLOAT NULL,
    created_at DATETIME NOT NULL
);
"""
        insert_tmp_sql = """
INSERT INTO #tmp_stock_rps_inc
(trade_date, stock_code, stock_name, rps5, rps10, rps20, rps60, rps120, pct_chg, turnover_rate,
 qfq_open, qfq_high, qfq_low, qfq_close, volume, amount, created_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""
        insert_new_sql = f"""
INSERT INTO dbo.{tn}
(trade_date, stock_code, stock_name, rps5, rps10, rps20, rps60, rps120, pct_chg, turnover_rate,
 qfq_open, qfq_high, qfq_low, qfq_close, volume, amount, created_at)
SELECT
    s.trade_date, s.stock_code, s.stock_name, s.rps5, s.rps10, s.rps20, s.rps60, s.rps120, s.pct_chg, s.turnover_rate,
    s.qfq_open, s.qfq_high, s.qfq_low, s.qfq_close, s.volume, s.amount, s.created_at
FROM #tmp_stock_rps_inc s
WHERE NOT EXISTS (
    SELECT 1
    FROM dbo.{tn} t
    WHERE t.trade_date = s.trade_date
      AND t.stock_code = s.stock_code
);
"""

        work = df.copy()
        td_col = pd.to_datetime(work["trade_date"], errors="coerce")
        work = work[td_col.notna()].copy()
        if work.empty:
            print("[INC][个股] trade_date 全为空，跳过。")
            return 0
        work["trade_date"] = td_col[td_col.notna()].dt.date.values
        work["stock_code"] = work["stock_code"].astype(str).str.strip()
        work = work[work["stock_code"] != ""].copy()
        if work.empty:
            print("[INC][个股] stock_code 全为空，跳过。")
            return 0

        min_d = work["trade_date"].min()
        max_d = work["trade_date"].max()
        t_filter = time.perf_counter()
        existing_keys: set[tuple[date, str]] = set()
        sql_exist = (
            f"SELECT CAST(trade_date AS DATE), LTRIM(RTRIM(CAST(stock_code AS NVARCHAR(16)))) "
            f"FROM dbo.{tn} WHERE trade_date >= ? AND trade_date <= ?"
        )
        with pyodbc.connect(self.conn_str) as conn:
            cursor = conn.cursor()
            cursor.execute(create_sql)
            cursor.execute(sql_exist, min_d, max_d)
            for row in cursor.fetchall():
                if not row or row[0] is None:
                    continue
                d = row[0].date() if isinstance(row[0], datetime) else row[0]
                c = str(row[1]).strip() if len(row) > 1 and row[1] is not None else ""
                if c:
                    existing_keys.add((d, c))
        if existing_keys:
            mask = [(d, c) not in existing_keys for d, c in zip(work["trade_date"], work["stock_code"])]
            work = work.loc[mask].copy()
        print(
            f"[INC][个股] Pandas anti-join 过滤: {len(df)} -> {len(work)}，"
            f"已存在key={len(existing_keys)}，耗时 {time.perf_counter() - t_filter:.2f}s"
        )
        if work.empty:
            print("[INC][个股] 候选均已存在，无需入库。")
            return 0

        def _nullable_float_col(series: pd.Series) -> np.ndarray:
            """转为 object 数组：非有限值 -> None，供 pyodbc 写 NULL。"""
            x = pd.to_numeric(series, errors="coerce").to_numpy(dtype=np.float64)
            out = np.empty(len(x), dtype=object)
            m = np.isfinite(x)
            out[~m] = None
            out[m] = x[m]
            return out

        def _nullable_name_col(series: pd.Series) -> list:
            """将名称列转为 Python 列表，缺失/空串转为 None，供 pyodbc 写 NULL。"""
            if series is None or len(series) == 0:
                return []
            out = []
            for v in series.values:
                if v is None or (isinstance(v, float) and np.isnan(v)):
                    out.append(None)
                elif pd.isna(v):
                    out.append(None)
                else:
                    s = str(v).strip()
                    out.append(s if s else None)
            return out

        t_rows = time.perf_counter()
        n = len(work)
        td_col = work["trade_date"]
        if pd.api.types.is_datetime64_any_dtype(td_col):
            trade_dates = list(td_col.dt.date)
        else:
            trade_dates = td_col.tolist()

        sc_col = work["stock_code"].astype(str).str.strip()
        stock_codes = sc_col.tolist()

        if "stock_name" in work.columns:
            names = _nullable_name_col(work["stock_name"])
        else:
            names = [None] * n

        r5 = _nullable_float_col(work["rps5"]) if "rps5" in work.columns else np.full(n, None, dtype=object)
        r10 = _nullable_float_col(work["rps10"]) if "rps10" in work.columns else np.full(n, None, dtype=object)
        r20 = _nullable_float_col(work["rps20"]) if "rps20" in work.columns else np.full(n, None, dtype=object)
        r60 = _nullable_float_col(work["rps60"]) if "rps60" in work.columns else np.full(n, None, dtype=object)
        r120 = _nullable_float_col(work["rps120"]) if "rps120" in work.columns else np.full(n, None, dtype=object)
        pct = _nullable_float_col(work["pct_chg"]) if "pct_chg" in work.columns else np.full(n, None, dtype=object)
        turn = (
            _nullable_float_col(work["turnover_rate"]) if "turnover_rate" in work.columns else np.full(n, None, dtype=object)
        )
        qo = _nullable_float_col(work["qfq_open"]) if "qfq_open" in work.columns else np.full(n, None, dtype=object)
        qh = _nullable_float_col(work["qfq_high"]) if "qfq_high" in work.columns else np.full(n, None, dtype=object)
        ql = _nullable_float_col(work["qfq_low"]) if "qfq_low" in work.columns else np.full(n, None, dtype=object)
        qc = _nullable_float_col(work["qfq_close"]) if "qfq_close" in work.columns else np.full(n, None, dtype=object)
        vol = _nullable_float_col(work["volume"]) if "volume" in work.columns else np.full(n, None, dtype=object)
        amt = _nullable_float_col(work["amount"]) if "amount" in work.columns else np.full(n, None, dtype=object)

        now_ts = datetime.now()
        print(f"[INC][个股] 列向量化准备: {time.perf_counter() - t_rows:.2f}s, 候选 {n} 条（分批写入临时表）")

        batch_size = stock_rps_executemany_batch_size()
        inserted = 0
        t_db = time.perf_counter()
        with pyodbc.connect(self.conn_str) as conn:
            cursor = conn.cursor()
            cursor.execute(create_sql)
            cursor.execute(create_tmp_sql)
            cursor.fast_executemany = True
            for start in range(0, n, batch_size):
                end = min(start + batch_size, n)
                chunk = list(
                    zip(
                        trade_dates[start:end],
                        stock_codes[start:end],
                        names[start:end],
                        r5[start:end],
                        r10[start:end],
                        r20[start:end],
                        r60[start:end],
                        r120[start:end],
                        pct[start:end],
                        turn[start:end],
                        qo[start:end],
                        qh[start:end],
                        ql[start:end],
                        qc[start:end],
                        vol[start:end],
                        amt[start:end],
                        itertools.repeat(now_ts, end - start),
                    )
                )
                cursor.executemany(insert_tmp_sql, chunk)
            cursor.execute(insert_new_sql)
            rc = cursor.rowcount
            inserted = int(rc) if rc is not None and rc >= 0 else 0
            conn.commit()
        print(f"[INC][个股] 批量写入临时表({batch_size}/批)+增量入库: {time.perf_counter() - t_db:.2f}s, 新增 {inserted} 条")
        return inserted



#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板块日频 RPS 写入 SQL Server。"""

from __future__ import annotations

import time
from datetime import date, datetime

import pandas as pd

from RPS_FINAL_06.config import RpsFinal06Config


class BoardRpsSqlWriter:
    """
    【作用】把板块维度的日频 RPS 宽表结果写入 SQL Server（建表、删区间内旧数据、批量插入）。

    表结构与列名与历史库表保持一致；另提供按 (trade_date, board_code) 去重后的增量插入。
    """

    def __init__(self, cfg: RpsFinal06Config):
        """
        根据配置组装 ODBC 连接串，并记录目标表名（board_rps_daily 或可配置名）。

        参数:
            cfg: 含 SQL Server 账号与表名的运行时配置。
        """
        self.cfg = cfg
        self.driver = self.detect_odbc_driver()
        self.table_name = cfg.sqlserver_table
        self.conn_str = (
            f"DRIVER={{{self.driver}}};"
            f"SERVER={cfg.sqlserver_host};"
            f"DATABASE={cfg.sqlserver_db};"
            f"UID={cfg.sqlserver_user};"
            f"PWD={cfg.sqlserver_password};"
            "Encrypt=No;"
            "TrustServerCertificate=Yes;"
        )

    @staticmethod
    def detect_odbc_driver() -> str:
        """
        在本机已安装的 ODBC 驱动列表中，按优先级挑选适用于 SQL Server 的驱动名。

        若探测失败则回退到 "ODBC Driver 17 for SQL Server" 字符串（连接时仍可能失败）。
        """
        preferred = [
            "ODBC Driver 17 for SQL Server",
            "ODBC Driver 18 for SQL Server",
            "ODBC Driver 13 for SQL Server",
            "SQL Server Native Client 11.0",
            "SQL Server Native Client 10.0",
            "SQL Server",
        ]
        try:
            import pyodbc

            available = [x for x in pyodbc.drivers()]
            for drv in preferred:
                if drv in available:
                    print(f"[DB] 使用 ODBC 驱动: {drv}")
                    return drv
            for drv in available:
                if "SQL Server" in drv:
                    print(f"[DB] 使用 ODBC 驱动: {drv}")
                    return drv
        except Exception as e:
            print(f"[DB] 探测 ODBC 驱动失败: {e}")
        return "ODBC Driver 17 for SQL Server"

    def write_daily_rps(self, df: pd.DataFrame) -> int:
        """
        全量覆盖写入：若表不存在则创建；删除 DataFrame 日期范围内的旧行后批量插入新行。

        参数:
            df: 含 trade_date、board_*、rps* 等列的板块日频表（与 board_rps_daily 对齐）。

        返回:
            实际插入的行数；df 为空时返回 0。
        """
        if df is None or df.empty:
            return 0

        import math
        import pyodbc

        create_sql = f"""
IF OBJECT_ID(N'dbo.{self.table_name}', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.{self.table_name} (
        id BIGINT IDENTITY(1,1) PRIMARY KEY,
        trade_date DATE NOT NULL,
        board_code NVARCHAR(16) NOT NULL,
        board_name NVARCHAR(128) NOT NULL,
        board_group NVARCHAR(16) NOT NULL,
        board_type NVARCHAR(32) NULL,
        rps5 FLOAT NULL,
        rps10 FLOAT NULL,
        rps20 FLOAT NULL,
        rps60 FLOAT NULL,
        rps120 FLOAT NULL,
        rps250 FLOAT NULL,
        zts INT NULL,
        created_at DATETIME NOT NULL DEFAULT(GETDATE())
    );
    CREATE INDEX IX_{self.table_name}_date_code ON dbo.{self.table_name}(trade_date, board_code);
END
ELSE IF COL_LENGTH(N'dbo.{self.table_name}', N'zts') IS NULL
BEGIN
    ALTER TABLE dbo.{self.table_name} ADD zts INT NULL;
END
"""

        delete_sql = f"DELETE FROM dbo.{self.table_name} WHERE trade_date >= ? AND trade_date <= ?"
        insert_sql = f"""
INSERT INTO dbo.{self.table_name}
(trade_date, board_code, board_name, board_group, board_type, rps5, rps10, rps20, rps60, rps120, rps250, zts, created_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""

        min_d = df["trade_date"].min()
        max_d = df["trade_date"].max()

        def _safe_num(v):
            if v is None:
                return None
            if pd.isna(v):
                return None
            try:
                fv = float(v)
            except Exception:
                return None
            if math.isnan(fv) or math.isinf(fv):
                return None
            return fv

        def _safe_zts(v):
            if v is None or (isinstance(v, float) and math.isnan(v)):
                return None
            if pd.isna(v):
                return None
            try:
                return int(float(v))
            except Exception:
                return None

        rows = []
        now_ts = datetime.now()
        for _, r in df.iterrows():
            rows.append(
                (
                    r["trade_date"],
                    r["board_code"],
                    r["board_name"],
                    r["board_group"],
                    r["board_type"],
                    _safe_num(r["rps5"]),
                    _safe_num(r["rps10"]),
                    _safe_num(r["rps20"]),
                    _safe_num(r["rps60"]),
                    _safe_num(r["rps120"]),
                    _safe_num(r["rps250"]),
                    _safe_zts(r["zts"]) if "zts" in df.columns else None,
                    now_ts,
                )
            )

        with pyodbc.connect(self.conn_str) as conn:
            cursor = conn.cursor()
            cursor.execute(create_sql)
            cursor.execute(delete_sql, min_d, max_d)
            cursor.fast_executemany = True
            cursor.executemany(insert_sql, rows)
            conn.commit()
        return len(rows)

    def write_daily_rps_incremental(self, df: pd.DataFrame) -> int:
        """板块 RPS 增量入库：仅插入不存在的 (trade_date, board_code)。"""
        if df is None or df.empty:
            print("[INC][板块] 输入为空，跳过。")
            return 0

        import math
        import pyodbc

        create_sql = f"""
IF OBJECT_ID(N'dbo.{self.table_name}', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.{self.table_name} (
        id BIGINT IDENTITY(1,1) PRIMARY KEY,
        trade_date DATE NOT NULL,
        board_code NVARCHAR(16) NOT NULL,
        board_name NVARCHAR(128) NOT NULL,
        board_group NVARCHAR(16) NOT NULL,
        board_type NVARCHAR(32) NULL,
        rps5 FLOAT NULL,
        rps10 FLOAT NULL,
        rps20 FLOAT NULL,
        rps60 FLOAT NULL,
        rps120 FLOAT NULL,
        rps250 FLOAT NULL,
        zts INT NULL,
        created_at DATETIME NOT NULL DEFAULT(GETDATE())
    );
    CREATE INDEX IX_{self.table_name}_date_code ON dbo.{self.table_name}(trade_date, board_code);
END
ELSE IF COL_LENGTH(N'dbo.{self.table_name}', N'zts') IS NULL
BEGIN
    ALTER TABLE dbo.{self.table_name} ADD zts INT NULL;
END
"""
        create_tmp_sql = """
IF OBJECT_ID('tempdb..#tmp_board_rps_inc') IS NOT NULL DROP TABLE #tmp_board_rps_inc;
CREATE TABLE #tmp_board_rps_inc (
    trade_date DATE NOT NULL,
    board_code NVARCHAR(16) NOT NULL,
    board_name NVARCHAR(128) NOT NULL,
    board_group NVARCHAR(16) NOT NULL,
    board_type NVARCHAR(32) NULL,
    rps5 FLOAT NULL,
    rps10 FLOAT NULL,
    rps20 FLOAT NULL,
    rps60 FLOAT NULL,
    rps120 FLOAT NULL,
    rps250 FLOAT NULL,
    zts INT NULL,
    created_at DATETIME NOT NULL
);
"""
        insert_tmp_sql = """
INSERT INTO #tmp_board_rps_inc
(trade_date, board_code, board_name, board_group, board_type, rps5, rps10, rps20, rps60, rps120, rps250, zts, created_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""
        insert_new_sql = f"""
INSERT INTO dbo.{self.table_name}
(trade_date, board_code, board_name, board_group, board_type, rps5, rps10, rps20, rps60, rps120, rps250, zts, created_at)
SELECT
    s.trade_date, s.board_code, s.board_name, s.board_group, s.board_type,
    s.rps5, s.rps10, s.rps20, s.rps60, s.rps120, s.rps250, s.zts, s.created_at
FROM #tmp_board_rps_inc s
WHERE NOT EXISTS (
    SELECT 1
    FROM dbo.{self.table_name} t
    WHERE t.trade_date = s.trade_date
      AND t.board_code = s.board_code
);
"""

        work = df.copy()
        td_col = pd.to_datetime(work["trade_date"], errors="coerce")
        work = work[td_col.notna()].copy()
        if work.empty:
            print("[INC][板块] trade_date 全为空，跳过。")
            return 0
        work["trade_date"] = td_col[td_col.notna()].dt.date.values
        work["board_code"] = work["board_code"].astype(str).str.strip()
        work = work[work["board_code"] != ""].copy()
        if work.empty:
            print("[INC][板块] board_code 全为空，跳过。")
            return 0

        min_d = work["trade_date"].min()
        max_d = work["trade_date"].max()
        t_filter = time.perf_counter()
        existing_keys: set[tuple[date, str]] = set()
        sql_exist = (
            f"SELECT CAST(trade_date AS DATE), LTRIM(RTRIM(CAST(board_code AS NVARCHAR(16)))) "
            f"FROM dbo.{self.table_name} WHERE trade_date >= ? AND trade_date <= ?"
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
            mask = [(d, c) not in existing_keys for d, c in zip(work["trade_date"], work["board_code"])]
            work = work.loc[mask].copy()
        print(
            f"[INC][板块] Pandas anti-join 过滤: {len(df)} -> {len(work)}，"
            f"已存在key={len(existing_keys)}，耗时 {time.perf_counter() - t_filter:.2f}s"
        )
        if work.empty:
            print("[INC][板块] 候选均已存在，无需入库。")
            return 0

        def _safe_num(v):
            if v is None:
                return None
            if pd.isna(v):
                return None
            try:
                fv = float(v)
            except Exception:
                return None
            if math.isnan(fv) or math.isinf(fv):
                return None
            return fv

        def _safe_zts(v):
            if v is None or (isinstance(v, float) and math.isnan(v)):
                return None
            if pd.isna(v):
                return None
            try:
                return int(float(v))
            except Exception:
                return None

        rows = []
        now_ts = datetime.now()
        for _, r in work.iterrows():
            rows.append(
                (
                    r["trade_date"],
                    r["board_code"],
                    r["board_name"],
                    r["board_group"],
                    r["board_type"],
                    _safe_num(r["rps5"]),
                    _safe_num(r["rps10"]),
                    _safe_num(r["rps20"]),
                    _safe_num(r["rps60"]),
                    _safe_num(r["rps120"]),
                    _safe_num(r["rps250"]),
                    _safe_zts(r["zts"]) if "zts" in work.columns else None,
                    now_ts,
                )
            )

        inserted = 0
        with pyodbc.connect(self.conn_str) as conn:  # incremental
            cursor = conn.cursor()
            cursor.execute(create_sql)
            cursor.execute(create_tmp_sql)
            cursor.fast_executemany = True
            cursor.executemany(insert_tmp_sql, rows)
            cursor.execute(insert_new_sql)
            # 同批 SELECT @@ROWCOUNT + fetchone 在 ODBC 17/18 下常触发：
            # "No results. Previous SQL was not a query."
            rc = cursor.rowcount
            inserted = int(rc) if rc is not None and rc >= 0 else 0
            conn.commit()
        print(f"[INC][板块] 候选 {len(rows)} 条，新增 {inserted} 条。")
        return inserted

    def _table_sql_ident(self) -> str:
        """dbo 限定名内安全表名（方括号）。"""
        t = str(self.table_name or "").strip() or "board_rps_daily"
        return f"[{t}]"

    def fetch_latest_trade_date(self) -> date | None:
        """板块 RPS 表中 MAX(trade_date)；无数据时为 None。"""
        import pyodbc

        sql = f"SELECT CAST(MAX(trade_date) AS DATE) AS mx FROM dbo.{self._table_sql_ident()}"
        with pyodbc.connect(self.conn_str) as conn:
            cur = conn.cursor()
            cur.execute(sql)
            row = cur.fetchone()
            if not row or row[0] is None:
                return None
            v = row[0]
            if isinstance(v, datetime):
                return v.date()
            if isinstance(v, date):
                return v
            return datetime.strptime(str(v)[:10], "%Y-%m-%d").date()

    def fetch_trade_dates_in_range(self, dmin: date, dmax: date) -> set[date]:
        """闭区间内已存在至少一行板块 RPS 的 trade_date 集合。"""
        import pyodbc

        sql = (
            f"SELECT CAST(trade_date AS DATE) AS d FROM dbo.{self._table_sql_ident()} "
            "WHERE trade_date >= ? AND trade_date <= ? GROUP BY trade_date"
        )
        out: set[date] = set()
        with pyodbc.connect(self.conn_str) as conn:
            cur = conn.cursor()
            cur.execute(sql, dmin, dmax)
            for row in cur.fetchall():
                if not row or row[0] is None:
                    continue
                v = row[0]
                if isinstance(v, datetime):
                    out.add(v.date())
                elif isinstance(v, date):
                    out.add(v)
                else:
                    out.add(datetime.strptime(str(v)[:10], "%Y-%m-%d").date())
        return out



#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板块成分股每日入库（tqcenter）。"""

from __future__ import annotations

import os
import time
from datetime import date

from read_tdx_blocks import load_rps_board_codes_from_tdxzs3
from trading_calendar_service import resolve_sector_constituents_trade_date

from RPS_FINAL_06.block_rps_analysis_service import normalize_board_code_for_db
from RPS_FINAL_06.board_rps_sql_writer import BoardRpsSqlWriter
from RPS_FINAL_06.config import RpsFinal06Config


_STOCKS_SHAPE_LOGGED = False


def maybe_log_tq_sector_stocks_shape_once(sector_code: str, stocks: list) -> None:
    """
    调试：打印通达信 get_stock_list_in_sector 返回结构（仅一次/进程）。

    环境变量 RPS_SECTOR_IMPORT_DEBUG_STOCKS=1 / true / yes 时启用。
    说明：该接口返回的是合约代码字符串列表，**不含**日期/时间字段；入库交易日由 resolve_sector_constituents_trade_date 决定。
    """
    global _STOCKS_SHAPE_LOGGED
    if _STOCKS_SHAPE_LOGGED:
        return
    env = os.environ.get("RPS_SECTOR_IMPORT_DEBUG_STOCKS", "").strip().lower()
    if env not in ("1", "true", "yes", "on"):
        return
    if not stocks:
        return
    _STOCKS_SHAPE_LOGGED = True
    first = stocks[0]
    sample = list(stocks[: min(5, len(stocks))])
    print(
        "[成分股][调试] get_stock_list_in_sector 返回结构（首块示例，板块="
        f"{sector_code!r}）："
        f" list 长度={len(stocks)}, "
        f"首元素类型={type(first).__name__}, 首元素值={first!r}, "
        f"前至多5个={sample!r}"
    )
    print(
        "[成分股][调试] 结论：接口仅为「代码字符串」列表，无行情日、无时间戳；"
        "sector_stocks_daily.trade_date 由本程序写入的 A 股交易日，与接口返回无关。"
    )


def _sector_code_passes_tdxzs3_whitelist(db_code: str, *, use_whitelist: bool, whitelist: set[str]) -> bool:
    """成分股入库白名单：开启时仅保留 tdxzs3 中的码；若白名单为空则退化为仅 880/881 开头的标准板块指数。"""
    if not db_code:
        return False
    if not use_whitelist:
        return True
    if whitelist:
        return db_code in whitelist
    return db_code.startswith("880") or db_code.startswith("881")


class SectorConstituentsDailyImporter:
    """
    【作用】通过通达信 tqcenter 拉取「板块 → 成分股」关系，写入 SQL Server 日表（sector_stocks_daily 或可配置）。

    与 PYPlugins「板块成分股每日入库.py」逻辑一致；依赖客户端已登录。不提供自动历史回填。
    ``trade_date`` 列为 A 股交易日（``trading_calendar_service.resolve_sector_constituents_trade_date``），
    不是调用 tq 接口时的系统日历日。
    """

    def __init__(self, cfg: RpsFinal06Config):
        """
        保存配置并构建与 BoardRpsSqlWriter 相同方式的 ODBC 连接串与目标表名。

        参数:
            cfg: 含 SQL 与 sector_stocks_table 的运行时配置。
        """
        self.cfg = cfg
        self.driver = BoardRpsSqlWriter.detect_odbc_driver()
        self.table_name = cfg.sector_stocks_table
        self.conn_str = (
            f"DRIVER={{{self.driver}}};"
            f"SERVER={cfg.sqlserver_host};"
            f"DATABASE={cfg.sqlserver_db};"
            f"UID={cfg.sqlserver_user};"
            f"PWD={cfg.sqlserver_password};"
            "Encrypt=No;"
            "TrustServerCertificate=Yes;"
        )

    def run(self) -> tuple[bool, int]:
        """
        全量替换模式：拉取全部板块成分股，删除该 **交易日** 键下旧数据后整批插入。

        ``trade_date`` 为 A 股交易日（期望最近交易日），非执行脚本时的系统日历日。

        返回:
            (整体是否成功, 写入行数)。tqcenter 不可用或初始化失败时返回 (False, 0)，不向外抛异常。
        """
        import pyodbc

        trade_date, td_note = resolve_sector_constituents_trade_date(None)
        print(f"[成分股] sector_stocks_daily.trade_date={trade_date.isoformat()} ({td_note})")
        tq = None
        try:
            from tqcenter import tq as tq_mod
        except ImportError as e:
            print(f"[成分股] 无法导入 tqcenter: {e}，跳过板块成分股入库。")
            return False, 0

        tq = tq_mod
        try:
            tq.initialize(os.path.abspath(__file__))
        except Exception as e:
            print(f"[成分股] 通达信 tq.initialize 失败: {e}（请确认客户端已登录），跳过。")
            try:
                tq.close()
            except Exception:
                pass
            return False, 0

        # 防止 tqcenter 内部流程在循环中反复 close/init：
        # 1) 外层已初始化一次；
        # 2) 抓取期间屏蔽 initialize/close/_auto_close；
        # 3) 完成后恢复原方法并仅真正 close 一次。
        _orig_init = tq.initialize
        _orig_close = tq.close
        _orig_auto_close = getattr(tq, "_auto_close", None)
        _noop = lambda *a, **k: None

        try:
            tq.initialize = _noop
            tq.close = _noop
            if _orig_auto_close is not None:
                tq._auto_close = _noop
            try:
                try:
                    # 禁用按 code 逐个反查名称（该过程会触发更多内部调用，易出现反复 close/init 日志）
                    sectors = tq.get_sector_list_with_names(fetch_name_by_code=False)
                except TypeError:
                    sectors = tq.get_sector_list_with_names()
                if not sectors:
                    try:
                        codes = tq.get_sector_list()
                    except Exception:
                        codes = []
                    sectors = [{"code": c, "name": c} for c in (codes or [])]

                use_wl = self.cfg.sector_stocks_use_tdxzs3_whitelist()
                wl: set[str] = set()
                if use_wl:
                    hq = (self.cfg.tdx_hq_cache_dir or "").strip()
                    wl = load_rps_board_codes_from_tdxzs3(hq if hq else None)
                    print(
                        f"[成分股] tdxzs3 白名单 {len(wl)} 个板块码（hy+gn+yjhy）；"
                        f"为 0 时退化为仅 880/881 前缀。关闭过滤：sector_stocks_use_tdxzs3_whitelist=false"
                    )

                rows = []
                total_sectors = len(sectors)
                for i, sector in enumerate(sectors, 1):
                    sector_code = sector.get("code") if isinstance(sector, dict) else None
                    if sector_code is None and isinstance(sector, dict):
                        sector_code = sector.get("block")
                    if not sector_code:
                        continue
                    sector_code_db = normalize_board_code_for_db(sector_code)
                    if not sector_code_db or not _sector_code_passes_tdxzs3_whitelist(
                        sector_code_db, use_whitelist=use_wl, whitelist=wl
                    ):
                        continue
                    sector_name = (sector.get("name") if isinstance(sector, dict) else None) or sector_code
                    try:
                        stocks = tq.get_stock_list_in_sector(sector_code, block_type=0)
                    except Exception as e:
                        print(f"[成分股] [{i}/{total_sectors}] {sector_code} 成分股失败: {e}")
                        stocks = []
                    if not stocks:
                        time.sleep(0.05)
                        continue
                    maybe_log_tq_sector_stocks_shape_once(sector_code, stocks)
                    for stock_code in stocks:
                        sc_db = normalize_board_code_for_db(stock_code)
                        if sc_db:
                            rows.append((trade_date, sector_code_db, str(sector_name).strip(), sc_db))
                    time.sleep(0.1)
            finally:
                tq.initialize = _orig_init
                tq.close = _orig_close
                if _orig_auto_close is not None:
                    tq._auto_close = _orig_auto_close

            if not rows:
                print("[成分股] 未收集到任何成分股记录。")
                return True, 0

            tn = self.table_name
            create_sql = f"""
IF OBJECT_ID(N'dbo.{tn}', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.{tn} (
        id INT IDENTITY(1,1) PRIMARY KEY,
        trade_date DATE NOT NULL,
        sector_code NVARCHAR(50) NOT NULL,
        sector_name NVARCHAR(200) NULL,
        stock_code NVARCHAR(20) NOT NULL,
        stock_name NVARCHAR(100) NULL,
        created_at DATETIME NOT NULL DEFAULT(GETDATE()),
        CONSTRAINT UQ_{tn}_sector_daily UNIQUE (trade_date, sector_code, stock_code)
    );
END
"""
            del_sql = f"DELETE FROM dbo.{tn} WHERE trade_date = ?"
            ins_sql = f"""
INSERT INTO dbo.{tn} (trade_date, sector_code, sector_name, stock_code)
VALUES (?, ?, ?, ?)
"""

            with pyodbc.connect(self.conn_str) as conn:
                cur = conn.cursor()
                cur.execute(create_sql)
                cur.execute(del_sql, trade_date)
                cur.fast_executemany = True
                cur.executemany(ins_sql, rows)
                conn.commit()

            print(f"[成分股] 入库 {len(rows)} 条 → {self.cfg.sqlserver_db}.dbo.{tn}")
            return True, len(rows)
        except Exception as e:
            print(f"[成分股] 入库失败: {e}")
            return False, 0
        finally:
            if tq is not None:
                try:
                    tq.close()
                except Exception:
                    pass

    def run_incremental(self, target_trade_date: date | None = None) -> tuple[bool, int]:
        """
        增量模式：不删除历史日数据，仅插入快照中数据库尚不存在的 (trade_date, sector_code, stock_code)。

        参数:
            target_trade_date: 显式 A 股交易日；省略则与全量相同，用期望最近交易日（非系统当天）。

        返回:
            (是否成功, 新增行数)；tq 不可用时 (False, 0)。
        """
        import pyodbc

        trade_date, td_note = resolve_sector_constituents_trade_date(target_trade_date)
        print(f"[INC][成分股] sector_stocks_daily.trade_date={trade_date.isoformat()} ({td_note})")
        tq = None
        try:
            from tqcenter import tq as tq_mod
        except ImportError as e:
            print(f"[INC][成分股] 无法导入 tqcenter: {e}，跳过板块成分股入库。")
            return False, 0

        tq = tq_mod
        try:
            tq.initialize(os.path.abspath(__file__))
        except Exception as e:
            print(f"[INC][成分股] 通达信 tq.initialize 失败: {e}（请确认客户端已登录），跳过。")
            try:
                tq.close()
            except Exception:
                pass
            return False, 0

        _orig_init = tq.initialize
        _orig_close = tq.close
        _orig_auto_close = getattr(tq, "_auto_close", None)
        _noop = lambda *a, **k: None

        try:
            tq.initialize = _noop
            tq.close = _noop
            if _orig_auto_close is not None:
                tq._auto_close = _noop
            try:
                try:
                    sectors = tq.get_sector_list_with_names(fetch_name_by_code=False)
                except TypeError:
                    sectors = tq.get_sector_list_with_names()
                if not sectors:
                    try:
                        codes = tq.get_sector_list()
                    except Exception:
                        codes = []
                    sectors = [{"code": c, "name": c} for c in (codes or [])]

                use_wl = self.cfg.sector_stocks_use_tdxzs3_whitelist()
                wl: set[str] = set()
                if use_wl:
                    hq = (self.cfg.tdx_hq_cache_dir or "").strip()
                    wl = load_rps_board_codes_from_tdxzs3(hq if hq else None)
                    print(
                        f"[INC][成分股] tdxzs3 白名单 {len(wl)} 个板块码（hy+gn+yjhy）；"
                        f"为 0 时退化为仅 880/881 前缀。"
                    )

                rows = []
                total_sectors = len(sectors)
                for i, sector in enumerate(sectors, 1):
                    sector_code = sector.get("code") if isinstance(sector, dict) else None
                    if sector_code is None and isinstance(sector, dict):
                        sector_code = sector.get("block")
                    if not sector_code:
                        continue
                    sector_code_db = normalize_board_code_for_db(sector_code)
                    if not sector_code_db or not _sector_code_passes_tdxzs3_whitelist(
                        sector_code_db, use_whitelist=use_wl, whitelist=wl
                    ):
                        continue
                    sector_name = (sector.get("name") if isinstance(sector, dict) else None) or sector_code
                    try:
                        stocks = tq.get_stock_list_in_sector(sector_code, block_type=0)
                    except Exception as e:
                        print(f"[INC][成分股] [{i}/{total_sectors}] {sector_code} 成分股失败: {e}")
                        stocks = []
                    if not stocks:
                        time.sleep(0.05)
                        continue
                    maybe_log_tq_sector_stocks_shape_once(sector_code, stocks)
                    for stock_code in stocks:
                        sc_db = normalize_board_code_for_db(stock_code)
                        if sc_db:
                            rows.append((trade_date, sector_code_db, str(sector_name).strip(), sc_db))
                    time.sleep(0.1)
            finally:
                tq.initialize = _orig_init
                tq.close = _orig_close
                if _orig_auto_close is not None:
                    tq._auto_close = _orig_auto_close

            if not rows:
                print("[INC][成分股] 未收集到任何成分股记录。")
                return True, 0

            tn = self.table_name
            create_sql = f"""
IF OBJECT_ID(N'dbo.{tn}', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.{tn} (
        id INT IDENTITY(1,1) PRIMARY KEY,
        trade_date DATE NOT NULL,
        sector_code NVARCHAR(50) NOT NULL,
        sector_name NVARCHAR(200) NULL,
        stock_code NVARCHAR(20) NOT NULL,
        stock_name NVARCHAR(100) NULL,
        created_at DATETIME NOT NULL DEFAULT(GETDATE()),
        CONSTRAINT UQ_{tn}_sector_daily UNIQUE (trade_date, sector_code, stock_code)
    );
END
"""
            create_tmp_sql = """
IF OBJECT_ID('tempdb..#tmp_sector_inc') IS NOT NULL DROP TABLE #tmp_sector_inc;
CREATE TABLE #tmp_sector_inc (
    trade_date DATE NOT NULL,
    sector_code NVARCHAR(50) NOT NULL,
    sector_name NVARCHAR(200) NULL,
    stock_code NVARCHAR(20) NOT NULL
);
"""
            insert_tmp_sql = """
INSERT INTO #tmp_sector_inc (trade_date, sector_code, sector_name, stock_code)
VALUES (?, ?, ?, ?)
"""
            insert_new_sql = f"""
INSERT INTO dbo.{tn} (trade_date, sector_code, sector_name, stock_code)
SELECT s.trade_date, s.sector_code, s.sector_name, s.stock_code
FROM #tmp_sector_inc s
WHERE NOT EXISTS (
    SELECT 1
    FROM dbo.{tn} t
    WHERE t.trade_date = s.trade_date
      AND t.sector_code = s.sector_code
      AND t.stock_code = s.stock_code
);
"""

            inserted = 0
            with pyodbc.connect(self.conn_str) as conn:
                cur = conn.cursor()
                cur.execute(create_sql)
                cur.execute(create_tmp_sql)
                cur.fast_executemany = True
                cur.executemany(insert_tmp_sql, rows)
                cur.execute(insert_new_sql)
                rc = cur.rowcount
                inserted = int(rc) if rc is not None and rc >= 0 else 0
                conn.commit()

            print(f"[INC][成分股] 候选 {len(rows)} 条，新增 {inserted} 条 → {self.cfg.sqlserver_db}.dbo.{tn}")
            return True, inserted
        except Exception as e:
            print(f"[INC][成分股] 入库失败: {e}")
            return False, 0
        finally:
            if tq is not None:
                try:
                    tq.close()
                except Exception:
                    pass



# -*- coding: utf-8 -*-
"""
批量生成全部A股涨停箱体模型 → 写入 SQL Server + Redis。

用法:
    cd c:/tool/RPS市场分析系统

    # 全量生成（全部A股，从2022年起）
    python bt_framework/examples/build_limit_up_boxes.py

    # 指定进程数
    python bt_framework/examples/build_limit_up_boxes.py --workers 8

    # 只处理指定股票
    python bt_framework/examples/build_limit_up_boxes.py --codes 000501,600519

    # 仅写入SQL（跳过Redis）
    python bt_framework/examples/build_limit_up_boxes.py --no-redis

数据流:
    TDX日线文件 → compute_boxes_for_df → SQL Server + Redis
"""

import argparse
import glob
import json
import os
import re
import sys
import time
import traceback
from datetime import datetime

import numpy as np
import pandas as pd

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _PROJECT_ROOT)

TDX_DIR = r"C:\tool\Tdx MPV V1.24++\T0002\export\1day"
START_DATE = pd.Timestamp("2022-01-01")


def _get_all_stock_codes():
    """从 TDX 导出目录获取全部股票代码列表"""
    files = glob.glob(os.path.join(TDX_DIR, "*.txt"))
    codes = set()
    for f in files:
        m = re.search(r"(\d{6})", os.path.basename(f))
        if m:
            codes.add(m.group(1))
    return sorted(codes)


def _load_stock_df(code):
    """加载单只股票的日线数据（从2022年起），返回 DataFrame 或 None"""
    from bt_framework.data_loader import resolve_file_path, parse_single_file

    file_path = resolve_file_path(code, tdx_dir=TDX_DIR)
    if not os.path.exists(file_path):
        return None

    try:
        _, df = parse_single_file(file_path)
        if df is None or len(df) < 10:
            return None

        df["date"] = pd.to_datetime(df["date"])
        df = df.sort_values("date").set_index("date")
        df["prev_close"] = df["Close"].shift(1)
        df = df[df.index >= START_DATE]

        # 统一列名：转小写首字母大写
        col_map = {}
        for col in df.columns:
            col_map[col.lower()] = col
        return df, col_map
    except Exception:
        return None


def _compute_and_format(code):
    """处理单只股票：加载数据 → 计算箱体 → 返回 (code, result_dict)"""
    from bt_framework.examples.limit_up_box import compute_boxes_for_df

    try:
        loaded = _load_stock_df(code)
        if loaded is None:
            return code, None
        df, _ = loaded

        result = compute_boxes_for_df(df, code=code)
        if result is None:
            return code, None

        # 去掉 index 字段（从 SQL 重建时会重新计算）
        for box in result["boxes"]:
            box.pop("bottom_idx", None)
            box.pop("top_idx", None)
            box.pop("break_idx", None)

        return code, result
    except Exception as e:
        return code, {"_error": str(e)[:200]}


# ── SQL / Redis 写入（主进程执行）──

def _get_db_helper():
    from SqlServerUtil import DBHelper
    from project_config import load_project_config
    cfg = load_project_config()
    sql_cfg = cfg.get("sqlserver", {})
    return DBHelper(
        db_host=sql_cfg.get("host", "127.0.0.1"),
        db_name=sql_cfg.get("database", "tdx"),
        db_user=sql_cfg.get("user", "sa"),
        db_password=sql_cfg.get("password", ""),
    )


def _ensure_table(db):
    create_sql = """
    IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'[dbo].[limit_up_boxes]') AND type in (N'U'))
    BEGIN
        CREATE TABLE [dbo].[limit_up_boxes] (
            [id]                INT IDENTITY(1,1) PRIMARY KEY,
            [stock_code]        VARCHAR(6) NOT NULL,
            [bottom_date]       DATE NOT NULL,
            [top_date]          DATE NOT NULL,
            [break_date]        DATE,
            [bottom_price]      DECIMAL(10,3) NOT NULL,
            [bottom_price_time] DATE NOT NULL,
            [top_price]         DECIMAL(10,3) NOT NULL,
            [top_price_time]    DATE NOT NULL,
            [box_size]          DECIMAL(8,2) NOT NULL,
            [candles_json]      NVARCHAR(MAX),
            [created_at]        DATETIME DEFAULT GETDATE(),
            [updated_at]        DATETIME DEFAULT GETDATE()
        );
        CREATE INDEX [IX_limit_up_boxes_code] ON [dbo].[limit_up_boxes]([stock_code]);
        CREATE INDEX [IX_limit_up_boxes_dates] ON [dbo].[limit_up_boxes]([stock_code], [bottom_date], [top_date]);
    END
    """
    db.exec_sql(create_sql)


def _save_to_sql(db, code, result, cursor=None):
    """将一只股票的箱体写入 SQL Server（先删旧数据，再批量插新）"""
    boxes = result.get("boxes", [])
    if not boxes:
        return 0

    own_cursor = cursor is None
    if own_cursor:
        conn = db.get_connection()
        cursor = conn.cursor()
    else:
        conn = None

    try:
        # 删除该股票的旧箱体
        cursor.execute("DELETE FROM [dbo].[limit_up_boxes] WHERE [stock_code] = ?", (code,))

        insert_sql = """
        INSERT INTO [dbo].[limit_up_boxes]
            ([stock_code],[bottom_date],[top_date],[break_date],[bottom_price],
             [bottom_price_time],[top_price],[top_price_time],[box_size],[candles_json])
        VALUES (?,?,?,?,?,?,?,?,?,?)
        """
        for box in boxes:
            candles_json = json.dumps(box.get("limit_up_candles", []), ensure_ascii=False)
            cursor.execute(insert_sql, (
                code,
                box["bottom_date"],
                box["top_date"],
                box.get("break_date"),
                box["bottom_price"],
                box.get("bottom_price_time", box["bottom_date"]),
                box["top_price"],
                box.get("top_price_time", box["top_date"]),
                box["box_size"],
                candles_json,
            ))

        if own_cursor:
            conn.commit()
        return len(boxes)
    finally:
        if own_cursor and conn:
            conn.close()


def _save_to_redis(r, code, result):
    """将一只股票的箱体写入 Redis"""
    try:
        cache_key = f"limit_up_box:v2:{code}"
        r.setex(cache_key, 86400, json.dumps(result, ensure_ascii=False))
        return True
    except Exception:
        return False


# ── 主入口 ──

def main():
    parser = argparse.ArgumentParser(description="全量生成涨停箱体模型")
    parser.add_argument("--workers", type=int, default=6, help="并行进程数（默认6）")
    parser.add_argument("--codes", type=str, default=None, help="逗号分隔的股票代码（不指定=全部A股）")
    parser.add_argument("--no-redis", action="store_true", help="跳过 Redis 写入")
    parser.add_argument("--no-sql", action="store_true", help="跳过 SQL 写入")
    parser.add_argument("--batch-size", type=int, default=200, help="每批提交的股票数（默认200）")
    args = parser.parse_args()

    # 1. 获取股票列表
    if args.codes:
        codes = [c.strip().zfill(6) for c in args.codes.split(",")]
    else:
        codes = _get_all_stock_codes()

    total = len(codes)
    print(f"{'='*60}")
    print(f"  涨停箱体批量生成")
    print(f"  股票数: {total}")
    print(f"  进程数: {args.workers}")
    print(f"  存 SQL: {'是' if not args.no_sql else '否'}")
    print(f"  存 Redis: {'是' if not args.no_redis else '否'}")
    print(f"  开始时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"{'='*60}\n")

    # 2. 初始化 SQL / Redis 连接（主进程）
    db = None
    redis_conn = None

    if not args.no_sql:
        print("[SQL] 连接 SQL Server...")
        db = _get_db_helper()
        _ensure_table(db)
        print("[SQL] 表已就绪")

    if not args.no_redis:
        try:
            import redis as _redis_lib
            redis_conn = _redis_lib.Redis(host="127.0.0.1", port=6379, db=0, decode_responses=True)
            redis_conn.ping()
            print("[Redis] 连接成功")
        except Exception as e:
            print(f"[Redis] 连接失败: {e}，跳过Redis写入")
            args.no_redis = True

    # 3. 多进程计算
    print(f"\n[计算] 启动 {args.workers} 个进程...")
    t0 = time.time()

    from multiprocessing import Pool

    box_count = 0
    stock_with_boxes = 0
    error_count = 0

    sql_buffer = {}  # code → result（待写入SQL）
    redis_buffer = {}  # code → result（待写入Redis）

    with Pool(processes=args.workers) as pool:
        for i, (code, result) in enumerate(pool.imap_unordered(_compute_and_format, codes, chunksize=1)):
            if result is None:
                continue
            if isinstance(result, dict) and "_error" in result:
                error_count += 1
                if error_count <= 5:
                    print(f"  [错误] {code}: {result['_error']}")
                continue

            n_boxes = len(result.get("boxes", []))
            box_count += n_boxes
            stock_with_boxes += 1

            # 缓冲写入
            if not args.no_sql:
                sql_buffer[code] = result
            if not args.no_redis and redis_conn:
                redis_buffer[code] = result

            # 批量提交
            batch_size = args.batch_size
            sql_buf_len = len(sql_buffer)
            redis_buf_len = len(redis_buffer)
            if sql_buf_len >= batch_size or redis_buf_len >= batch_size:
                if not args.no_sql and len(sql_buffer) >= batch_size:
                    _flush_sql(db, sql_buffer)
                    sql_buffer.clear()

                if not args.no_redis and redis_conn and len(redis_buffer) >= batch_size:
                    _flush_redis(redis_conn, redis_buffer)
                    redis_buffer.clear()

            # 进度日志
            done = i + 1
            if done % 100 == 0 or done == total:
                elapsed = time.time() - t0
                rate = done / elapsed if elapsed > 0 else 0
                print(f"  进度: {done}/{total} ({100*done/total:.1f}%) | "
                      f"有箱体: {stock_with_boxes} | 总箱体: {box_count} | "
                      f"速度: {rate:.1f}只/秒 | 耗时: {elapsed:.0f}秒")

    # 4. 刷出剩余缓冲
    if sql_buffer and not args.no_sql:
        _flush_sql(db, sql_buffer)
    if redis_buffer and not args.no_redis and redis_conn:
        _flush_redis(redis_conn, redis_buffer)

    # 5. 汇总
    elapsed = time.time() - t0
    print(f"\n{'='*60}")
    print(f"  完成!")
    print(f"  总股票: {total}")
    print(f"  有箱体: {stock_with_boxes} 只")
    print(f"  总箱体: {box_count} 个")
    print(f"  错误: {error_count}")
    print(f"  总耗时: {elapsed:.0f}秒 ({elapsed/60:.1f}分钟)")
    print(f"  结束时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"{'='*60}")


def _flush_sql(db, buffer):
    """批量写入 SQL Server"""
    try:
        conn = db.get_connection()
        cursor = conn.cursor()
        for code, result in buffer.items():
            try:
                _save_to_sql(db, code, result, cursor=cursor)
            except Exception as e:
                print(f"  [SQL错误] {code}: {e}")
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"  [SQL批量写入失败]: {e}")


def _flush_redis(r, buffer):
    """批量写入 Redis（pipeline）"""
    try:
        pipe = r.pipeline()
        for code, result in buffer.items():
            cache_key = f"limit_up_box:v2:{code}"
            pipe.setex(cache_key, 86400, json.dumps(result, ensure_ascii=False))
        pipe.execute()
    except Exception as e:
        print(f"  [Redis批量写入失败]: {e}")


if __name__ == "__main__":
    main()

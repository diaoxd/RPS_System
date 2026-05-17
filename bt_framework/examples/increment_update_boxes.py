# -*- coding: utf-8 -*-
"""
涨停箱体增量更新 — 每天收盘后运行，只更新有新K线的股票。

用法:
    cd c:/tool/RPS市场分析系统

    # 增量更新（默认4进程）
    python bt_framework/examples/increment_update_boxes.py

    # 指定进程数
    python bt_framework/examples/increment_update_boxes.py --workers 8

    # 强制全量扫描（忽略last_update检查）
    python bt_framework/examples/increment_update_boxes.py --force

与 build_limit_up_boxes.py 的区别:
    - 不删除旧箱体，使用 MERGE 按 (stock_code, bottom_date, top_date) 去重
    - 只处理有新K线的股票（而非全部5524只）
    - 通过 Redis 记录上次更新日期，避免无数据时重复运行
"""

import argparse
import glob
import json
import os
import re
import sys
import time
from datetime import datetime, date

import pandas as pd

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _PROJECT_ROOT)

TDX_DIR = r"C:\tool\Tdx MPV V1.24++\T0002\export\1day"
START_DATE = pd.Timestamp("2022-01-01")
REDIS_LAST_UPDATE_KEY = "limit_up_box:last_update"


def _get_all_stock_codes():
    files = glob.glob(os.path.join(TDX_DIR, "*.txt"))
    codes = set()
    for f in files:
        m = re.search(r"(\d{6})", os.path.basename(f))
        if m:
            codes.add(m.group(1))
    return sorted(codes)


def _get_latest_date_from_file(code):
    """快速读取一只股票数据文件的最新日期（只读最后几行，不解析全量）

    文件格式 (gbk编码): 第1-2行为头部, 数据行逗号分隔: date,Open,High,Low,Close,volume,amount
    """
    from bt_framework.data_loader import resolve_file_path

    file_path = resolve_file_path(code, tdx_dir=TDX_DIR)
    if not os.path.exists(file_path):
        return None

    try:
        with open(file_path, "r", encoding="gbk", errors="ignore") as fh:
            lines = fh.readlines()
            # 跳过前2行头部，从后往前找第一条有效数据行
            for line in reversed(lines):
                line = line.strip()
                if not line:
                    continue
                parts = [x.strip() for x in line.split(",")]
                if len(parts) >= 7:
                    return parts[0]  # YYYY-MM-DD
        return None
    except Exception:
        return None


def _load_stock_df(code):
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
        df = df[df.index >= START_DATE]

        col_map = {}
        for col in df.columns:
            col_map[col.lower()] = col
        return df, col_map
    except Exception:
        return None


def _compute_and_format(code):
    """处理单只股票：加载数据 → 计算箱体 → 返回 (code, result_dict)（供多进程调用）"""
    from bt_framework.examples.limit_up_box import compute_boxes_for_df

    try:
        loaded = _load_stock_df(code)
        if loaded is None:
            return code, None
        df, _ = loaded

        result = compute_boxes_for_df(df, code=code)
        if result is None:
            return code, None

        for box in result["boxes"]:
            box.pop("bottom_idx", None)
            box.pop("top_idx", None)
            box.pop("break_idx", None)

        return code, result
    except Exception as e:
        return code, {"_error": str(e)[:200]}


def _get_redis():
    try:
        import redis as _redis_lib
        r = _redis_lib.Redis(host="127.0.0.1", port=6379, db=0, decode_responses=True)
        r.ping()
        return r
    except Exception as e:
        print(f"[Redis] 连接失败: {e}")
        return None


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


def _flush_sql(db, buffer):
    """批量 MERGE 写入 SQL Server"""
    merge_sql = """
    MERGE [dbo].[limit_up_boxes] AS target
    USING (SELECT ? AS [stock_code], ? AS [bottom_date], ? AS [top_date]) AS source
    ON target.[stock_code] = source.[stock_code]
       AND target.[bottom_date] = source.[bottom_date]
       AND target.[top_date] = source.[top_date]
    WHEN MATCHED THEN
        UPDATE SET [break_date]=?, [bottom_price]=?, [bottom_price_time]=?,
                   [top_price]=?, [top_price_time]=?, [box_size]=?,
                   [candles_json]=?, [updated_at]=GETDATE()
    WHEN NOT MATCHED THEN
        INSERT ([stock_code],[bottom_date],[top_date],[break_date],[bottom_price],
                [bottom_price_time],[top_price],[top_price_time],[box_size],[candles_json])
        VALUES (?,?,?,?,?,?,?,?,?,?);
    """

    conn = db.get_connection()
    cursor = conn.cursor()
    try:
        for code, result in buffer.items():
            boxes = result.get("boxes", [])
            for box in boxes:
                candles_json = json.dumps(box.get("limit_up_candles", []), ensure_ascii=False)
                cursor.execute(merge_sql, (
                    code, box["bottom_date"], box["top_date"],
                    box.get("break_date"), box["bottom_price"], box.get("bottom_price_time", box["bottom_date"]),
                    box["top_price"], box.get("top_price_time", box["top_date"]), box["box_size"],
                    candles_json,
                    code, box["bottom_date"], box["top_date"],
                    box.get("break_date"), box["bottom_price"], box.get("bottom_price_time", box["bottom_date"]),
                    box["top_price"], box.get("top_price_time", box["top_date"]), box["box_size"],
                    candles_json,
                ))
        conn.commit()
    finally:
        conn.close()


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


def main():
    parser = argparse.ArgumentParser(description="涨停箱体增量更新")
    parser.add_argument("--workers", type=int, default=4, help="并行进程数（默认4）")
    parser.add_argument("--force", action="store_true", help="强制全量扫描，忽略last_update")
    parser.add_argument("--batch-size", type=int, default=200, help="每批提交的股票数（默认200）")
    args = parser.parse_args()

    print(f"{'='*60}")
    print(f"  涨停箱体增量更新")
    print(f"  进程数: {args.workers}")
    print(f"  开始时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"{'='*60}\n")

    # 1. Redis
    print("[Redis] 连接...")
    r = _get_redis()
    if r is None:
        print("[Redis] 不可用，退出")
        return

    # 2. 上次更新日期
    last_update_str = r.get(REDIS_LAST_UPDATE_KEY)
    last_update = None
    if last_update_str:
        try:
            last_update = date.fromisoformat(last_update_str)
        except ValueError:
            pass
    print(f"[状态] 上次更新日期: {last_update or '(首次运行)'}")

    # 3. 最新交易日期（多只参考股票取最大，兼容 YYYY-MM-DD 和 YYYY/MM/DD）
    print("[检测] 确定最新交易日期...")
    ref_codes = ["000001", "600519", "300750", "688981"]
    latest_trade_date = None
    for rc in ref_codes:
        d = _get_latest_date_from_file(rc)
        if d:
            try:
                dt = date.fromisoformat(d.replace("/", "-"))
                if latest_trade_date is None or dt > latest_trade_date:
                    latest_trade_date = dt
            except ValueError:
                pass
    print(f"[检测] 最新交易日期: {latest_trade_date}")

    if latest_trade_date is None:
        print("[错误] 无法确定最新交易日期，退出")
        return

    # 4. 无新数据则退出
    if not args.force and last_update and last_update >= latest_trade_date:
        print(f"\n  无新数据 (last_update={last_update} >= latest_trade_date={latest_trade_date})")
        print(f"  无需更新，退出。")
        return

    # 5. 扫描全部股票，筛选最新日期 >= latest_trade_date 的
    all_codes = _get_all_stock_codes()
    total = len(all_codes)
    print(f"\n[扫描] 检查 {total} 只股票的最新日期...")

    t0 = time.time()
    codes_to_update = []
    codes_no_new_data = 0
    codes_no_file = 0

    for i, code in enumerate(all_codes):
        latest = _get_latest_date_from_file(code)
        if latest is None:
            codes_no_file += 1
            continue
        try:
            dt = date.fromisoformat(latest.replace("/", "-"))
        except ValueError:
            codes_no_file += 1
            continue

        if args.force or dt >= latest_trade_date:
            codes_to_update.append(code)
        else:
            codes_no_new_data += 1

        if (i + 1) % 1000 == 0:
            print(f"  扫描: {i+1}/{total} ...")

    scan_elapsed = time.time() - t0
    print(f"  扫描完成: {scan_elapsed:.1f}秒")
    print(f"  需更新: {len(codes_to_update)} 只")
    print(f"  无新数据: {codes_no_new_data} 只")
    print(f"  无文件: {codes_no_file} 只")

    if not codes_to_update:
        print(f"\n  所有股票已是最新，无需更新。")
        r.set(REDIS_LAST_UPDATE_KEY, latest_trade_date.isoformat())
        return

    # 6. 初始化 SQL
    print("\n[SQL] 连接 SQL Server...")
    db = _get_db_helper()
    _ensure_table(db)
    print("[SQL] 表已就绪")

    # 7. 多进程计算 + 批量写入
    print(f"\n[计算] 启动 {args.workers} 个进程，处理 {len(codes_to_update)} 只股票...")
    from multiprocessing import Pool

    t1 = time.time()
    box_count = 0
    stock_with_boxes = 0
    error_count = 0
    processed = 0

    sql_buffer = {}
    redis_buffer = {}

    with Pool(processes=args.workers) as pool:
        for code, result in pool.imap_unordered(_compute_and_format, codes_to_update, chunksize=1):
            processed += 1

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

            sql_buffer[code] = result
            redis_buffer[code] = result

            batch_size = args.batch_size
            if len(sql_buffer) >= batch_size:
                _flush_sql(db, sql_buffer)
                sql_buffer.clear()

            if len(redis_buffer) >= batch_size:
                _flush_redis(r, redis_buffer)
                redis_buffer.clear()

            if processed % 100 == 0 or processed == len(codes_to_update):
                elapsed = time.time() - t1
                rate = processed / elapsed if elapsed > 0 else 0
                print(f"  进度: {processed}/{len(codes_to_update)} ({100*processed/len(codes_to_update):.1f}%) | "
                      f"有箱体: {stock_with_boxes} | 总箱体: {box_count} | "
                      f"速度: {rate:.1f}只/秒 | 耗时: {elapsed:.0f}秒")

    # 8. 刷出剩余缓冲
    if sql_buffer:
        _flush_sql(db, sql_buffer)
    if redis_buffer:
        _flush_redis(r, redis_buffer)

    # 9. 更新 last_update
    r.set(REDIS_LAST_UPDATE_KEY, latest_trade_date.isoformat())
    print(f"\n[状态] 已更新 last_update = {latest_trade_date}")

    # 10. 汇总
    elapsed = time.time() - t0
    print(f"\n{'='*60}")
    print(f"  完成!")
    print(f"  处理股票: {len(codes_to_update)}")
    print(f"  有箱体: {stock_with_boxes} 只")
    print(f"  新增/更新箱体: {box_count} 个")
    print(f"  错误: {error_count}")
    print(f"  总耗时: {elapsed:.0f}秒 ({elapsed/60:.1f}分钟)")
    print(f"  结束时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()

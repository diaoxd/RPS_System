# -*- coding: utf-8 -*-
"""前复权 60 分钟 → Redis minute:60（kline-web 展示，替换旧非复权数据）

数据源 minute_60_qfq.pkl（通达信前复权，最新 2026-09-29），与回测买卖信号同口径。
逐只用 data.pop() 取出即释放，避免 1.84GB dict 常驻导致内存累积溢出。

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/data_prep/import_60_qfq_to_redis.py
"""
import gc
import time

import pandas as pd
import redis

SRC = r"c:\tool\RPS市场分析系统\bt_framework\data\minute_60_qfq.pkl"
COLS = ["day", "open", "high", "low", "close", "volume", "amount"]


def df_to_json(df):
    sub = df[["dt", "open", "high", "low", "close", "volume", "amount"]].copy()
    sub["day"] = sub["dt"].dt.strftime("%Y-%m-%d %H:%M")
    for c in ["open", "high", "low", "close", "volume", "amount"]:
        sub[c] = sub[c].astype(float)
    out = sub[COLS].to_json(orient="records", double_precision=3)
    del sub
    return out


def main():
    r = redis.Redis(host="127.0.0.1", port=6379, db=0)
    r.ping()

    data = pd.read_pickle(SRC)
    n = len(data)
    print(f"读入 {n} 只，开始写 Redis minute:60 ...", flush=True)

    old = r.keys("minute:60:*")
    if old:
        r.delete(*old)
        print(f"清理旧 minute:60 key {len(old)} 个", flush=True)

    t0 = time.time()
    pipe = r.pipeline()
    batch = 0
    codes = list(data.keys())
    for i, code in enumerate(codes):
        df = data.pop(code)  # 取出即从 dict 移除，释放该只内存
        pipe.set(f"minute:60:{code}", df_to_json(df))
        del df
        batch += 1
        if batch >= 200:
            pipe.execute()
            pipe = r.pipeline()
            batch = 0
            gc.collect()
        if (i + 1) % 1000 == 0:
            print(f"  进度 {i+1}/{n}，耗时 {time.time()-t0:.0f}s", flush=True)
    if batch > 0:
        pipe.execute()

    print(f"完成 {n} 只，耗时 {time.time()-t0:.0f}s，内存 {r.info('memory')['used_memory_human']}", flush=True)


if __name__ == "__main__":
    main()

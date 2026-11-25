# -*- coding: utf-8 -*-
"""5分钟前复权 → 60分钟 → 直接写 Redis minute:60（流式，避免 1.84GB pkl 内存爆炸）

复用 aggregate_60_qfq 的 read_min5 / aggregate_60，逐只聚合后立即写 Redis，
内存峰值 = 单只股票 60 分钟 DataFrame，不落地大 pkl。

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/data_prep/aggregate_60_qfq_to_redis.py
"""
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed

import pandas as pd
import redis

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from aggregate_60_qfq import read_min5, aggregate_60, MIN5_DIR  # noqa: E402

COLS = ["day", "open", "high", "low", "close", "volume", "amount"]


def df_to_json(df):
    sub = df[["dt", "open", "high", "low", "close", "volume", "amount"]].copy()
    sub["day"] = pd.to_datetime(sub["dt"]).dt.strftime("%Y-%m-%d %H:%M")
    for c in ["open", "high", "low", "close", "volume", "amount"]:
        sub[c] = sub[c].astype(float)
    return sub[COLS].to_json(orient="records", double_precision=3)


def process_one(args):
    """worker：读 + 聚合一只。返回 (code, df60|None)。"""
    code, path = args
    try:
        df5 = read_min5(path)
        if df5 is None or df5.empty:
            return code, None
        return code, aggregate_60(df5)
    except Exception:
        return code, None


def main():
    files = sorted(f for f in os.listdir(MIN5_DIR) if f.endswith(".txt"))
    tasks = [(f.replace(".txt", "").replace("#", ""), os.path.join(MIN5_DIR, f)) for f in files]
    print(f"共 {len(tasks)} 只，聚合 5分钟前复权 → 60分钟 → Redis", flush=True)

    r = redis.Redis(host="127.0.0.1", port=6379, db=0)
    r.ping()
    old = r.keys("minute:60:*")
    if old:
        r.delete(*old)
        print(f"清理旧 minute:60 key {len(old)} 个", flush=True)

    t0 = time.time()
    done = ok = 0
    pipe = r.pipeline()
    batch = 0
    with ProcessPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(process_one, t): t[0] for t in tasks}
        for fut in as_completed(futs):
            code, df60 = fut.result()
            done += 1
            if df60 is None:
                continue
            pipe.set(f"minute:60:{code}", df_to_json(df60))
            batch += 1
            ok += 1
            if batch >= 300:
                pipe.execute()
                pipe = r.pipeline()
                batch = 0
            if done % 500 == 0:
                print(f"  进度 {done}/{len(tasks)}，成功 {ok}，耗时 {time.time()-t0:.0f}s", flush=True)
    if batch > 0:
        pipe.execute()

    print(f"完成 {ok}/{len(tasks)} 只，耗时 {time.time()-t0:.0f}s，内存 {r.info('memory')['used_memory_human']}", flush=True)


if __name__ == "__main__":
    main()

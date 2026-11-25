# -*- coding: utf-8 -*-
"""
分钟数据导入 Redis（供 kline-web 分钟周期展示）

把 minute_5/15/30/60.pkl 逐只写入 Redis：
  key   : minute:{period}:{code}   （code 带 SH/SZ/BJ 前缀）
  value : JSON 数组 [{day, open, high, low, close, volume, amount}, ...]
          day = "YYYY-MM-DD HH:MM"

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/data_prep/import_minute_to_redis.py [5,15,30,60]
"""
import json
import os
import sys
import time

import pandas as pd
import redis

BASE = r"c:\tool\RPS市场分析系统\bt_framework\data"
PERIODS = {
    5: "minute_5.pkl", 15: "minute_15.pkl", 30: "minute_30.pkl", 60: "minute_60.pkl",
}
COLS = ["day", "open", "high", "low", "close", "volume", "amount"]


def df_to_json(df):
    """分钟 DataFrame → JSON 数组字符串（向量化，精简字段）"""
    sub = df[["dt", "open", "high", "low", "close", "volume", "amount"]].copy()
    sub["day"] = pd.to_datetime(sub["dt"]).dt.strftime("%Y-%m-%d %H:%M")
    sub["open"] = sub["open"].astype(float)
    sub["high"] = sub["high"].astype(float)
    sub["low"] = sub["low"].astype(float)
    sub["close"] = sub["close"].astype(float)
    sub["volume"] = sub["volume"].astype(float)
    sub["amount"] = sub["amount"].astype(float)
    return sub[COLS].to_json(orient="records", double_precision=3)


def main():
    which = sys.argv[1].split(",") if len(sys.argv) > 1 else None
    if which:
        periods = [int(x) for x in which]
    else:
        periods = [60, 30, 15, 5]  # 从小到大，先快速看到效果

    r = redis.Redis(host="localhost", port=6379, db=0)
    r.ping()

    t0 = time.time()
    total_keys = 0
    for period in periods:
        fname = PERIODS[period]
        path = os.path.join(BASE, fname)
        print(f"\n[{period}分钟] 读取 {fname} ...", flush=True)
        data = pd.read_pickle(path)
        n = len(data)
        print(f"  共 {n} 只，开始写入 Redis ...", flush=True)

        pipe = r.pipeline()
        batch = 0
        for i, (code, df) in enumerate(data.items()):
            payload = df_to_json(df)
            pipe.set(f"minute:{period}:{code}", payload)
            batch += 1
            if batch >= 300:
                pipe.execute()
                pipe = r.pipeline()
                batch = 0
            if (i + 1) % 1000 == 0:
                print(f"  进度 {i+1}/{n}，耗时 {time.time()-t0:.0f}s", flush=True)
        if batch > 0:
            pipe.execute()
        total_keys += n
        print(f"  [{period}分钟] 完成 {n} 只，累计耗时 {time.time()-t0:.0f}s", flush=True)
        del data  # 释放内存，避免峰值过高

    print(f"\n全部完成：{total_keys} 个 key，总耗时 {time.time()-t0:.0f}s")
    print(f"  Redis 内存占用: {r.info('memory')['used_memory_human']}")


if __name__ == "__main__":
    main()

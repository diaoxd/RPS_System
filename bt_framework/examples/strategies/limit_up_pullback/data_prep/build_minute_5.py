# -*- coding: utf-8 -*-
"""
阶段0补充 - 生成 minute_5.pkl

读通达信 5minute/*.txt（GBK/TAB，前复权），不聚合，直接存成 {code: DataFrame}
供阶段2信号层的 7.5 信号（5分钟 MA5 金叉 MA20，做T信号）使用。

输出：bt_framework/data/minute_5.pkl
  列：date, dt, open, high, low, close, volume, amount（与 minute_15/30/60 一致）

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/data_prep/build_minute_5.py
"""
import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed

import pandas as pd

MIN5_DIR = r"C:\tool\Tdx MPV V1.24++\T0002\export\5minute"
OUT = r"c:\tool\RPS市场分析系统\bt_framework\data\minute_5.pkl"

COLS = ["date", "time", "open", "high", "low", "close", "volume", "amount"]


def read_min5(path):
    """读单只5分钟TXT → DataFrame（date/time/OHLCV/amount）"""
    rows = []
    with open(path, "r", encoding="gbk", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line or "日期" in line or "开盘" in line:
                continue
            parts = line.split("\t")
            if len(parts) < 8:
                continue
            rows.append(parts)
    if not rows:
        return None
    df = pd.DataFrame(rows, columns=COLS)
    df = df[~df["date"].str.contains("/00", na=False)]  # 过滤脏日期
    for c in ["open", "high", "low", "close", "volume", "amount"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def _to_dt(df):
    """date(YYYY/MM/DD) + time(HHMM) → datetime"""
    t = df["time"].astype(str).str.zfill(4)
    return pd.to_datetime(df["date"] + " " + t.str[:2] + ":" + t.str[2:],
                          format="%Y/%m/%d %H:%M")


def process_one(args):
    """worker：读一只5分钟，加 dt，统一列与类型"""
    code, path = args
    df5 = read_min5(path)
    if df5 is None or df5.empty:
        return code, None
    df5["dt"] = _to_dt(df5)
    df5 = df5[["date", "dt", "open", "high", "low", "close", "volume", "amount"]]
    for c in ["open", "high", "low", "close"]:
        df5[c] = df5[c].astype("float32")
    df5["volume"] = df5["volume"].astype("int64")
    df5["amount"] = df5["amount"].astype("float64")
    return code, df5.reset_index(drop=True)


def main():
    files = sorted(f for f in os.listdir(MIN5_DIR) if f.endswith(".txt"))
    tasks = [(f.replace(".txt", "").replace("#", ""), os.path.join(MIN5_DIR, f)) for f in files]
    print(f"共 {len(tasks)} 只，读取5分钟数据 ...", flush=True)

    data = {}
    t0 = time.time()
    done = ok = 0
    with ProcessPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(process_one, t): t[0] for t in tasks}
        for fut in as_completed(futs):
            code = futs[fut]
            try:
                c, df = fut.result()
                if df is None:
                    done += 1
                    continue
                data[c] = df
                ok += 1
            except Exception as e:
                print(f"[异常] {code}: {e}", flush=True)
            done += 1
            if done % 500 == 0:
                print(f"  进度 {done}/{len(tasks)}，成功 {ok}，耗时 {time.time()-t0:.0f}s", flush=True)

    pd.to_pickle(data, OUT)
    n = sum(len(v) for v in data.values())
    print(f"\n完成：{ok}/{len(tasks)} 只 / {n} 行")
    print(f"  minute_5.pkl: {len(data)} 只 / {os.path.getsize(OUT)/1e9:.2f} GB / 耗时 {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()

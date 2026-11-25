# -*- coding: utf-8 -*-
"""
阶段0 - 5分钟 → 15/30/60 分钟聚合

读通达信 5minute/*.txt（GBK/TAB，前复权），按天内序号分组升频：
  15分钟 = 每3根5分钟；30分钟 = 每6根；60分钟 = 每12根
序号分组天然处理午休断点（11:30 → 13:05），每天得到 16/8/4 根标准K线。

输出（pickle，{code: DataFrame}，o/h/l/c 为 float32 省内存）：
  bt_framework/data/minute_15.pkl / minute_30.pkl / minute_60.pkl
  列：date, dt, open, high, low, close, volume, amount

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/data_prep/aggregate_minute.py
"""
import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed

import pandas as pd

MIN5_DIR = r"C:\tool\Tdx MPV V1.24++\T0002\export\5minute"
OUT_DIR = r"c:\tool\RPS市场分析系统\bt_framework\data"

COLS = ["date", "time", "open", "high", "low", "close", "volume", "amount"]
PERIODS = {15: 3, 30: 6, 60: 12}  # 周期(分钟): 每几根5分钟合成一根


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
    # 过滤非法日期行（通达信脏数据，如 "2004/00/00"，月/日为 00）
    df = df[~df["date"].str.contains("/00", na=False)]
    for c in ["open", "high", "low", "close", "volume", "amount"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def _to_dt(df):
    """date(YYYY/MM/DD) + time(HHMM) → datetime"""
    t = df["time"].astype(str).str.zfill(4)
    return pd.to_datetime(df["date"] + " " + t.str[:2] + ":" + t.str[2:],
                          format="%Y/%m/%d %H:%M")


def aggregate(df5, k):
    """5分钟按天内序号每k根聚合 → 升频K线"""
    d = df5.copy()
    d["idx"] = d.groupby("date").cumcount()      # 当天第几根 0~47
    d["bucket"] = d["idx"] // k                  # 升频桶序号
    g = d.groupby(["date", "bucket"], sort=False)
    out = g.agg(
        time=("time", "last"),
        open=("open", "first"),
        high=("high", "max"),
        low=("low", "min"),
        close=("close", "last"),
        volume=("volume", "sum"),
        amount=("amount", "sum"),
    ).reset_index().drop(columns=["bucket"])
    out["dt"] = _to_dt(out)
    out = out[["date", "dt", "open", "high", "low", "close", "volume", "amount"]]
    for c in ["open", "high", "low", "close"]:
        out[c] = out[c].astype("float32")
    out["volume"] = out["volume"].astype("int64")
    out["amount"] = out["amount"].astype("float64")
    return out.reset_index(drop=True)


def process_one(args):
    """worker：读+聚合一只，返回 (code, {period: df})"""
    code, path = args
    df5 = read_min5(path)
    if df5 is None or df5.empty:
        return code, None
    return code, {p: aggregate(df5, k) for p, k in PERIODS.items()}


def main():
    files = sorted(f for f in os.listdir(MIN5_DIR) if f.endswith(".txt"))
    tasks = [(f.replace(".txt", "").replace("#", ""), os.path.join(MIN5_DIR, f)) for f in files]
    print(f"共 {len(tasks)} 只股票，聚合周期 {list(PERIODS.keys())}")

    agg = {p: {} for p in PERIODS}  # {period: {code: df}}
    t0 = time.time()
    done = ok = 0
    with ProcessPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(process_one, t): t[0] for t in tasks}
        for fut in as_completed(futs):
            code = futs[fut]
            try:
                c, result = fut.result()
                if result is None:
                    done += 1
                    continue
                for p, df in result.items():
                    agg[p][c] = df
                ok += 1
            except Exception as e:
                print(f"[异常] {code}: {e}", flush=True)
            done += 1
            if done % 500 == 0:
                print(f"  进度 {done}/{len(tasks)}，成功 {ok}，耗时 {time.time()-t0:.0f}s", flush=True)

    for p in PERIODS:
        out = os.path.join(OUT_DIR, f"minute_{p}.pkl")
        pd.to_pickle(agg[p], out)
        n = sum(len(v) for v in agg[p].values())
        print(f"  minute_{p}.pkl: {len(agg[p])} 只 / {n} 行 / {os.path.getsize(out)/1e6:.1f} MB")
        del agg[p]  # 写一个周期释放一个，压峰值内存

    print(f"\n完成：{ok}/{len(tasks)} 只，耗时 {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()

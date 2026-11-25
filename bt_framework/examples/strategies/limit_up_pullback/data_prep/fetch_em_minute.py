# -*- coding: utf-8 -*-
"""
拉取东方财富分钟级股票数据（5/15/30/60分钟，前复权）
用于补充通达信分钟数据缺失的 2020~2025 历史区间。

原理：直接调用东方财富 push2his 接口，不依赖 akshare，可控并发/重试/限流。

用法：
    # 1) 探查历史深度（拉一只股票，看最早能到哪一天）
    PYTHONIOENCODING=utf-8 python data_prep/fetch_em_minute.py --probe --codes 000001 --klt 5

    # 2) 拉指定股票（前复权，指定起止日期）
    PYTHONIOENCODING=utf-8 python data_prep/fetch_em_minute.py --codes 000001,600519 --klt 5 --start 20200101 --end 20260915

    # 3) 全市场（需先准备股票列表，多进程）
    PYTHONIOENCODING=utf-8 python data_prep/fetch_em_minute.py --all --klt 5 --workers 8 --out data/em_min5.pkl
"""
import os
import sys
import time
import json
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed

import pandas as pd
import requests

# ── 常量 ──
KLT_MAP = {1: "1", 5: "5", 15: "15", 30: "30", 60: "60"}
FQT = 1  # 1=前复权, 0=不复权, 2=后复权
BASE_URL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"

# 东方财富 klines 每个元素按逗号分隔，字段顺序固定：
# 时间, 开, 高, 低, 收, 成交量(手), 成交额, 振幅%, 涨跌幅%, 涨跌额, 换手率%
COLS = ["time", "open", "high", "low", "close", "volume", "amount", "amplitude", "pct_chg", "chg", "turnover"]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": "https://quote.eastmoney.com/",
}


def _secid(code):
    """6位代码 → 东财 secid。沪市(6/9开头)=1.，深市(0/3开头)、北证(8/4开头)=0.。"""
    code = str(code).zfill(6)
    prefix = "1" if code[0] in ("6", "9") else "0"
    return f"{prefix}.{code}"


def _build_url(secid, klt, beg, end, lmt=100000):
    klt_str = KLT_MAP[klt]
    params = {
        "secid": secid,
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
        "klt": klt_str,
        "fqt": FQT,
        "beg": beg,      # 0 = 全部；否则 YYYYMMDD
        "end": end,      # 0 = 至今；否则 YYYYMMDD
        "lmt": lmt,
    }
    qs = "&".join(f"{k}={v}" for k, v in params.items())
    return f"{BASE_URL}?{qs}"


def fetch_min_kline(code, klt=5, beg="0", end="20500101", retry=3, sleep=0.15):
    """拉取单只股票的分钟K线，返回 DataFrame（时间戳为 datetime，升序）。失败返回 None。"""
    secid = _secid(code)
    url = _build_url(secid, klt, beg, end)
    for attempt in range(retry):
        try:
            resp = requests.get(url, headers=HEADERS, timeout=15)
            data = resp.json()
            klines = (data.get("data") or {}).get("klines")
            if not klines:
                return None
            rows = [line.split(",") for line in klines]
            df = pd.DataFrame(rows, columns=COLS)
            df["time"] = pd.to_datetime(df["time"])
            for c in ["open", "high", "low", "close", "volume", "amount",
                      "amplitude", "pct_chg", "chg", "turnover"]:
                df[c] = pd.to_numeric(df[c], errors="coerce")
            df = df.sort_values("time").reset_index(drop=True)
            return df
        except Exception as e:
            if attempt == retry - 1:
                print(f"[失败] {code}: {e}", flush=True)
                return None
            time.sleep(sleep * (attempt + 1))
    return None


def _probe(codes, klt):
    """探查历史深度：拉每只股票，打印最早/最新日期、总根数。"""
    print(f"探查周期 klt={klt}（{KLT_MAP[klt]}分钟），前复权 fqt={FQT}")
    print("=" * 70)
    for code in codes:
        t0 = time.time()
        df = fetch_min_kline(code, klt=klt)
        if df is None or df.empty:
            print(f"  {code}: 无数据")
            continue
        print(f"  {code}: {len(df)} 根 | {df['time'].min()} ~ {df['time'].max()} | 耗时{time.time()-t0:.1f}s")
        print(f"         首根: {df.iloc[0]['time']} O={df.iloc[0]['open']} C={df.iloc[0]['close']}")
    print("=" * 70)


def _worker(args):
    """多进程 worker（模块级，Windows spawn 要求）。"""
    code, klt, beg, end = args
    return code, fetch_min_kline(code, klt=klt, beg=beg, end=end)


def _batch(codes, klt, beg, end, workers, out):
    """多进程批量拉取，结果存 pickle。"""
    tasks = [(c, klt, beg, end) for c in codes]
    result = {}
    done = 0
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(_worker, t): t[0] for t in tasks}
        for fut in as_completed(futs):
            code = futs[fut]
            try:
                c, df = fut.result()
                if df is not None and not df.empty:
                    result[c] = df
            except Exception as e:
                print(f"[异常] {code}: {e}", flush=True)
            done += 1
            if done % 200 == 0:
                print(f"  进度 {done}/{len(codes)}，成功 {len(result)}，耗时 {time.time()-t0:.0f}s", flush=True)
    if out:
        pd.to_pickle(result, out)
        print(f"已保存 {len(result)} 只 → {out}")
    return result


def main():
    ap = argparse.ArgumentParser(description="拉取东方财富分钟数据")
    ap.add_argument("--probe", action="store_true", help="探查历史深度（单只，不保存）")
    ap.add_argument("--codes", type=str, default="", help="逗号分隔的6位代码")
    ap.add_argument("--all", action="store_true", help="拉全市场（需在代码里配置股票列表来源）")
    ap.add_argument("--klt", type=int, default=5, choices=[1, 5, 15, 30, 60], help="周期（分钟）")
    ap.add_argument("--start", type=str, default="0", help="开始日期 YYYYMMDD，0=全部")
    ap.add_argument("--end", type=str, default="20500101", help="结束日期 YYYYMMDD")
    ap.add_argument("--workers", type=int, default=6, help="并发进程数")
    ap.add_argument("--out", type=str, default="", help="输出 pickle 路径")
    args = ap.parse_args()

    if args.probe:
        codes = args.codes.split(",") if args.codes else ["000001", "600519", "300750"]
        _probe(codes, args.klt)
        return

    if args.all:
        # 全市场股票列表：从项目增强日线缓存里取全部代码（去前缀→6位）
        proj = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", "data", "stock_daily_enhanced.pkl"))
        daily = pd.read_pickle(proj)
        codes = sorted({c[-6:] for c in daily["code"].unique()})
        print(f"全市场股票数：{len(codes)}")
    elif args.codes:
        codes = args.codes.split(",")
    else:
        print("请用 --codes 或 --all 指定股票范围")
        return

    out = args.out or f"em_min{KLT_MAP[args.klt]}.pkl"
    _batch(codes, args.klt, args.start, args.end, args.workers, out)


if __name__ == "__main__":
    main()

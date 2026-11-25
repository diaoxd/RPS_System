# -*- coding: utf-8 -*-
"""5分钟前复权 → 60分钟前复权聚合 + 低价值/缺失/负价统计。

读 5minute/qianfuquan/*.txt（前复权，GBK/TAB），按天内序号每 12 根 5 分钟
聚合成 1 根 60 分钟（午休断点 11:30→13:05 天然对齐，每天 4 根标准 60 分钟 K 线）。

统计口径（对齐 build_qianfuquan_exright.py 的 DROP:<0.5 规则）：
  用 60 分钟收盘价最小值 min(close) 判定：
    缺失   = 文件读不到 / 无有效数据行
    负价   = min(close) < 0（高分红股早期前复权为负，与通达信界面一致）
    0~0.5  = 0 <= min(close) < 0.5（前复权失真低价）
    正常   = min(close) >= 0.5

输出：bt_framework/data/minute_60_qfq.pkl  {code: DataFrame}
  列 date/dt/open/high/low/close/volume/amount

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/data_prep/aggregate_60_qfq.py
"""
import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed

import pandas as pd

MIN5_DIR = r"C:\tool\Tdx MPV V1.24++\T0002\export\5minute\qianfuquan"
OUT = r"c:\tool\RPS市场分析系统\bt_framework\data\minute_60_qfq.pkl"

COLS = ["date", "time", "open", "high", "low", "close", "volume", "amount"]


def read_min5(path):
    """读单只 5 分钟前复权 TXT → DataFrame。"""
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
    t = df["time"].astype(str).str.zfill(4)
    return pd.to_datetime(df["date"] + " " + t.str[:2] + ":" + t.str[2:],
                          format="%Y/%m/%d %H:%M")


def aggregate_60(df5):
    """5 分钟按天内序号每 12 根聚合 → 60 分钟 K 线。"""
    d = df5.copy()
    d["idx"] = d.groupby("date").cumcount()
    d["bucket"] = d["idx"] // 12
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
    """worker：读 + 聚合一只。返回 (code, df60|None, min_close, 状态)。"""
    code, path = args
    try:
        df5 = read_min5(path)
    except Exception:
        return code, None, None, "read_error"
    if df5 is None or df5.empty:
        return code, None, None, "empty"
    try:
        df60 = aggregate_60(df5)
    except Exception:
        return code, None, None, "agg_error"
    if df60.empty:
        return code, None, None, "empty"
    min_close = float(df60["close"].min())
    return code, df60, min_close, "ok"


def main():
    files = sorted(f for f in os.listdir(MIN5_DIR) if f.endswith(".txt"))
    tasks = [(f.replace(".txt", "").replace("#", ""), os.path.join(MIN5_DIR, f)) for f in files]
    print(f"共 {len(tasks)} 只，聚合 5分钟前复权 → 60分钟 ...", flush=True)

    data = {}
    stats = {"ok": [], "empty": [], "read_error": [], "agg_error": []}
    min_close_by_code = {}

    t0 = time.time()
    done = 0
    with ProcessPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(process_one, t): t[0] for t in tasks}
        for fut in as_completed(futs):
            code = futs[fut]
            try:
                c, df60, min_close, status = fut.result()
                stats[status].append(c)
                if status == "ok":
                    data[c] = df60
                    min_close_by_code[c] = min_close
            except Exception as e:
                stats["read_error"].append(code)
                print(f"[异常] {code}: {e}", flush=True)
            done += 1
            if done % 500 == 0:
                print(f"  进度 {done}/{len(tasks)}，耗时 {time.time()-t0:.0f}s", flush=True)

    pd.to_pickle(data, OUT)
    n = sum(len(v) for v in data.values())
    print(f"\nminute_60_qfq.pkl: {len(data)} 只 / {n} 行 / "
          f"{os.path.getsize(OUT)/1e9:.2f} GB / 耗时 {time.time()-t0:.0f}s", flush=True)

    # ── 统计 ──
    neg = [c for c, mc in min_close_by_code.items() if mc < 0]
    low_half = [c for c, mc in min_close_by_code.items() if 0 <= mc < 0.5]
    normal = [c for c, mc in min_close_by_code.items() if mc >= 0.5]
    missing = stats["empty"] + stats["read_error"] + stats["agg_error"]

    print("\n===== 60分钟前复权 质量统计 =====", flush=True)
    print(f"  总文件数       : {len(tasks)}", flush=True)
    print(f"  正常(>=0.5元)  : {len(normal)} 只", flush=True)
    print(f"  低于0.5元(非负): {len(low_half)} 只", flush=True)
    print(f"  负价(<0)       : {len(neg)} 只", flush=True)
    print(f"  缺失/读失败    : {len(missing)} 只", flush=True)
    print(f"\n  → 低于0.5元合计（含负价）: {len(low_half)+len(neg)} 只", flush=True)
    print(f"  → 缺失或负价合计          : {len(missing)+len(neg)} 只", flush=True)

    if neg:
        print(f"\n  [负价样本前30] {', '.join(sorted(neg)[:30])}", flush=True)
    if missing:
        print(f"\n  [缺失样本前30] {', '.join(sorted(missing)[:30])}", flush=True)

    # 低价值名单落盘
    low_path = os.path.join(os.path.dirname(OUT), "minute_60_qfq_low_priced.txt")
    with open(low_path, "w", encoding="utf-8") as f:
        f.write("# 60分钟前复权 min(close)<0.5 的股票（负价 + 0~0.5）\n")
        for c in sorted(neg + low_half):
            f.write(c + "\n")
    print(f"\n  低价值名单已写: {low_path}（{len(neg)+len(low_half)} 只）", flush=True)


if __name__ == "__main__":
    main()

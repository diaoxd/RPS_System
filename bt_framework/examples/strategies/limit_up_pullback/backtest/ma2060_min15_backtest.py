# -*- coding: utf-8 -*-
"""
涨停回调买入 —— 15分钟 MA20 金叉 MA60 择时（测试版）

规则（已确认 2026-09-26）：
  选股   ：复用 select/candidates.pkl（涨停基因 + 回调三档 + 缩量，已完成）
  买入   ：涨停后 11 个交易日窗口内，15分钟 MA20 上穿 MA60（金叉），下一根K线开盘价
  卖出   ：15分钟 MA20 下穿 MA60（死叉，下一根开盘价） 或 跌破买入价 5% 止损，先触发者优先
  T+1    ：买入当天触发卖出 → 顺延到下一交易日首根K线开盘价
  仓位   ：本金 30w，每只固定 3w，每天最多 6 只，同股不重复持仓
  过滤   ：bad_minute_codes.txt 脏票；买入日开盘即一字涨停 → 买不进跳过

输出   ：trades_ma2060.pkl（交易记录）+ 基础统计

用法   ：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/backtest/ma2060_min15_backtest.py [limit]
    limit 可选：只处理前 N 只候选（单股验证用）
"""
import os
import sys
import time

import numpy as np
import pandas as pd
import MyTT

BASE = r"c:\tool\RPS市场分析系统\bt_framework"
CAND = os.path.join(BASE, r"examples\strategies\limit_up_pullback\select\candidates.pkl")
MIN15 = os.path.join(BASE, r"data\minute_15.pkl")
DAILY = os.path.join(BASE, r"data\stock_daily_enhanced.pkl")
OUT = os.path.join(BASE, r"examples\strategies\limit_up_pullback\backtest\trades_ma2060.pkl")

# ── 参数 ──
CAPITAL = 300000          # 本金
POS_PER = 30000           # 每只固定仓位
MAX_DAILY = 6             # 每天最多买 6 只
STOP_LOSS = 0.05          # 止损 5%
FEE = 0.001               # 手续费单边千分之一
WIN_DAYS = 11             # 回调窗口：涨停后交易日数
WARMUP_DAYS = 20          # 分钟指标预热：往前多读交易日数（MA60 需 60 根≈4 天，20 天足够）
MIN_START = pd.Timestamp("2025-02-05")


def _slice(mdf, warmup_start, win_start, win_end):
    """切片 [warmup_start, win_end 15:00]，返回 (sub, valid)。
    valid=True 的行属于 11 天信号窗口；其余为预热行（只参与指标计算）。"""
    lo = pd.Timestamp(warmup_start)
    hi = pd.Timestamp(win_end) + pd.Timedelta(hours=15)
    sub = mdf[(mdf["dt"] >= lo) & (mdf["dt"] <= hi)].reset_index(drop=True)
    valid = (sub["dt"] >= pd.Timestamp(win_start)).values
    return sub, valid


def golden_cross(s1, s2):
    """s1 上穿 s2 → bool 数组（首元素 False）"""
    return MyTT.CROSS(np.asarray(s1, dtype=float), np.asarray(s2, dtype=float))


def is_limit_up(pct_chg, board):
    """是否涨停"""
    if board == "main":
        return pct_chg >= 0.098
    return pct_chg > 0.10


def classify_board(code):
    """代码 → main(主板) / reg(注册制)"""
    if code.startswith("SH"):
        return "reg" if code[2:].startswith("688") else "main"
    if code.startswith("SZ"):
        return "reg" if code[2:].startswith(("300", "301")) else "main"
    return "reg"  # BJ 北证


def next_day_open(sub, buy_date):
    """买入日之后第一个交易日的首根K线（T+1 顺延用），返回 Series 或 None"""
    buy = pd.Timestamp(buy_date).normalize()
    d = pd.to_datetime(sub["dt"]).dt.normalize()
    later = sub[d > buy]
    if len(later) == 0:
        return None
    return later.iloc[0]


def resolve_pair(code, limit_date, daily_df, m15):
    """单只候选 → 一笔买入+卖出配对。返回 dict 或 None（无金叉/数据不足）"""
    ddf = daily_df.reset_index(drop=True)
    pos = ddf.index[ddf["date"] == limit_date].tolist()
    if not pos or pos[0] + 1 >= len(ddf):
        return None
    idx = pos[0]
    win = ddf.iloc[idx + 1: idx + 1 + WIN_DAYS]
    if len(win) == 0:
        return None
    win_start = win["date"].iloc[0]
    win_end = win["date"].iloc[-1]
    warmup_start = ddf["date"].iloc[max(0, idx - WARMUP_DAYS)]

    sub, valid = _slice(m15, warmup_start, win_start, win_end)
    if len(sub) < 60:
        return None
    c = sub["close"].values.astype(float)
    h = sub["high"].values.astype(float)
    l = sub["low"].values.astype(float)
    o = sub["open"].values.astype(float)
    dt = sub["dt"].values

    # 均线（四舍五入到分，避免浮点假金叉）
    ma20 = np.round(MyTT.MA(c, 20), 2)
    ma60 = np.round(MyTT.MA(c, 60), 2)
    up_cross = golden_cross(ma20, ma60) & valid      # 金叉
    dn_cross = golden_cross(ma60, ma20)              # 死叉（ma60 上穿 ma20）

    # 买入：窗口内首个金叉 → 下一根开盘
    buy_idx_cand = np.flatnonzero(up_cross)
    if len(buy_idx_cand) == 0:
        return None
    j = buy_idx_cand[0]
    if j + 1 >= len(sub):
        return None
    buy_idx = j + 1
    buy_price = o[buy_idx]
    buy_dt = dt[buy_idx]
    buy_date = pd.Timestamp(buy_dt).normalize()

    # 卖出：从买入后下一根起，止损优先于死叉
    stop_price = round(buy_price * (1 - STOP_LOSS), 3)
    sell_idx = sell_price = reason = None
    for i in range(buy_idx + 1, len(sub)):
        if l[i] <= stop_price:                       # 盘中触及止损
            sell_idx, sell_price, reason = i, stop_price, "止损"
            break
        if dn_cross[i]:                              # 收盘确认死叉 → 下一根开盘
            if i + 1 < len(sub):
                sell_idx, sell_price, reason = i + 1, o[i + 1], "死叉"
            else:
                sell_idx, sell_price, reason = i, c[i], "死叉"
            break
    if sell_idx is None:
        return None   # 无死叉无止损，不做（窗口内未触发）

    sell_dt = dt[sell_idx]
    # T+1：卖出落在买入当天 → 顺延到下一交易日首根开盘价
    if pd.Timestamp(sell_dt).normalize() == buy_date:
        nxt = next_day_open(sub, buy_date)
        if nxt is None:
            return None
        sell_dt = nxt["dt"]
        sell_price = float(nxt["open"])

    return {
        "code": code, "limit_date": limit_date,
        "buy_dt": buy_dt, "buy_price": round(float(buy_price), 3),
        "sell_dt": sell_dt, "sell_price": round(float(sell_price), 3),
        "reason": reason,
    }


def main(limit=None):
    print("加载候选 + 日线 + 15分钟 ...", flush=True)
    cand = pd.read_pickle(CAND)
    daily = pd.read_pickle(DAILY)
    min15 = pd.read_pickle(MIN15)

    # 脏票过滤
    BAD_PATH = os.path.join(BASE, r"data\bad_minute_codes.txt")
    bad = set()
    if os.path.exists(BAD_PATH):
        with open(BAD_PATH, encoding="utf-8") as f:
            bad = {ln.strip() for ln in f if ln.strip()}
    if bad:
        n1 = len(cand)
        cand = cand[~cand["code"].isin(bad)].reset_index(drop=True)
        print(f"  [过滤] 脏票 {len(bad)} 只，候选 {n1} → {len(cand)}", flush=True)

    cand = cand[cand["limit_date"] >= MIN_START].reset_index(drop=True)
    if limit:
        cand = cand.head(limit).reset_index(drop=True)
        print(f"  [调试] 仅处理前 {limit} 个候选", flush=True)

    daily_map = {c: g for c, g in daily.groupby("code")}
    del daily

    # ── ① 信号配对层：每只独立算出买卖对 ──
    print(f"配对信号（{len(cand)} 候选）...", flush=True)
    pairs = []
    t0 = time.time()
    for i, r in cand.iterrows():
        code = r["code"]
        ddf = daily_map.get(code)
        m15 = min15.get(code)
        if ddf is None or m15 is None:
            continue
        p = resolve_pair(code, r["limit_date"], ddf, m15)
        if p is not None:
            p["gene"] = r["gene"]
            p["tier"] = r["tier"]
            p["chase_high"] = r["chase_high"]
            pairs.append(p)
        if (i + 1) % 500 == 0:
            print(f"  进度 {i+1}/{len(cand)}，命中 {len(pairs)}，耗时 {time.time()-t0:.0f}s", flush=True)

    print(f"配对完成：命中 {len(pairs)} 笔买卖对，耗时 {time.time()-t0:.0f}s", flush=True)

    # ── ② 仓位约束层：事件驱动，买入占用资金、卖出回笼资金 ──
    # 每笔买卖对拆成 buy / sell 两个事件，按时间排序；同时刻 sell 先于 buy（先回笼再买）
    events = []
    for p in pairs:
        events.append((pd.Timestamp(p["buy_dt"]), "buy", p))
        events.append((pd.Timestamp(p["sell_dt"]), "sell", p))
    events.sort(key=lambda e: (e[0], 0 if e[1] == "sell" else 1))

    cash = CAPITAL
    positions = {}   # code -> True（持仓中）
    trades = []
    skip = {}
    daily_buy = {}   # date -> 当天买入数
    def bump(reason):
        skip[reason] = skip.get(reason, 0) + 1
    n_bought = 0
    peak_used = 0

    for dt, kind, p in events:
        code = p["code"]
        if kind == "sell":
            if code in positions:   # 只有实际买入的才回笼资金
                shares = POS_PER / p["buy_price"]
                cash += shares * p["sell_price"] * (1 - FEE)
                del positions[code]
            continue
        # buy 事件
        day = dt.normalize()
        if code in positions:
            bump("同股重复")
            continue
        if daily_buy.get(day, 0) >= MAX_DAILY:
            bump("每日上限")
            continue
        need = POS_PER * (1 + FEE)
        if cash < need:
            bump("资金不足")
            continue
        cash -= need
        shares = POS_PER / p["buy_price"]
        sell_amount = shares * p["sell_price"] * (1 - FEE)
        cost = shares * p["buy_price"] * (1 + FEE)
        profit = sell_amount - cost
        positions[code] = True
        daily_buy[day] = daily_buy.get(day, 0) + 1
        n_bought += 1
        peak_used = max(peak_used, sum(POS_PER for _ in positions))
        trades.append({
            "code": code, "gene": p["gene"], "tier": p["tier"],
            "buy_dt": p["buy_dt"], "buy_price": p["buy_price"],
            "sell_dt": p["sell_dt"], "sell_price": p["sell_price"],
            "reason": p["reason"], "profit": round(float(profit), 2),
            "hold_days": int((pd.Timestamp(p["sell_dt"]) - pd.Timestamp(p["buy_dt"])).days),
            "chase_high": p["chase_high"],
        })

    td = pd.DataFrame(trades)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    td.to_pickle(OUT)

    # ── 统计 ──
    print(f"\n完成：候选 {len(cand)}，配对 {len(pairs)}，实际成交 {len(td)} 笔，期末现金 {cash:.0f}，峰值占用 {peak_used:.0f}/{CAPITAL}")
    if skip:
        print(f"  跳过原因: {skip}")
    if len(td):
        win = td[td["profit"] > 0]
        total = td["profit"].sum()
        print(f"  总盈亏 {total:+,.0f}  收益率 {total/CAPITAL:+.2%}")
        print(f"  胜率 {len(win)/len(td):.1%}（{len(win)}/{len(td)}）")
        print(f"  平均单笔 {td['profit'].mean():+,.0f}  平均持有 {td['hold_days'].mean():.1f} 天")
        print("  卖出原因分布:")
        print(td.groupby("reason").size().to_string())
        print("  盈亏分布（按回调档位）:")
        print(td.groupby("tier")["profit"].agg(["count", "mean", "sum"]).to_string())
    print(f"  已保存 → {OUT}")


if __name__ == "__main__":
    lim = int(sys.argv[1]) if len(sys.argv) > 1 else None
    main(limit=lim)

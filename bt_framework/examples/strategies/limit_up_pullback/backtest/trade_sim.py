# -*- coding: utf-8 -*-
"""
阶段3 - 交易模拟

规则（2026-10 动态仓位版）：
  仓位：动态分配 —— 单仓 = min(现金×90% ÷ 当天剩余信号数, 单仓上限)
        信号少→重仓、信号多→轻仓；去掉复利放大
  买入：信号后下一根K线开盘价（分钟信号=下一根分钟K线；日线信号=次日开盘）
  止损：跌破买入价 5% 全仓
  止盈：保本分档移动止盈 —— 浮盈≥5%启用，最高价回落分档卖出
        （>20%回落5% / >10%回落7% / ≥5%回落10%），保本线=成本价
  约束：本金30w，每天最多3只（按信号时间先后），同股不重复持仓
  未触发止损止盈 → 持有到回测结束平仓

输出：trades.pkl（交易记录）+ 基础统计
"""
import os
import sys
from bisect import bisect_right

import numpy as np
import pandas as pd

BASE = r"c:\tool\RPS市场分析系统\bt_framework"

# 卖出规则子策略包路径（backtest/ 目录）加入 sys.path，供 from sell_rules import ...
_BACKTEST_DIR = os.path.join(BASE, r"examples\strategies\limit_up_pullback\backtest")
if _BACKTEST_DIR not in sys.path:
    sys.path.insert(0, _BACKTEST_DIR)
from sell_rules import get_rule, list_rules
SIGNALS = os.path.join(BASE, r"examples\strategies\limit_up_pullback\signal\signals.pkl")
DAILY = os.path.join(BASE, r"data\stock_daily_enhanced.pkl")
MIN60 = os.path.join(BASE, r"data\minute_60_qfq.pkl")
MIN15 = os.path.join(BASE, r"data\minute_15.pkl")
WEEKLY = os.path.join(BASE, r"data\stock_weekly.pkl")
OUT = os.path.join(BASE, r"examples\strategies\limit_up_pullback\backtest\trades.pkl")

# ── 参数 ──
SIGNAL_VERSION = "V9"     # "V9"=突破0.382日收盘买入; "V8"=日线SKDJ金叉(金叉日收盘买入); "V7"=原7.1~7.7(次日开盘)
POSITION = {
    "7.1": 60000, "7.1.1": 60000, "7.2": 50000, "7.3.1": 50000, "7.3.2": 60000,
    "7.3.3": 70000, "7.4": 50000, "日线": 50000,
}
CAPITAL = 300000          # 本金
MIN_AMOUNT = 30000        # 资金无限模式下每只股固定买入金额（假设都满足3万）
MAX_DAILY = 3             # 每天最多买3只
FEE = 0.001               # 手续费单边千分之一
SELL_RULE = "v12c_upper_shadow"   # 卖出规则子策略（见 sell_rules/ 注册表）：v12_baseline / ma10_clear / v12b_partial / v12c_upper_shadow
CASH_BUFFER = 0.10        # 动态仓位：每次买入留10%现金缓冲，不一次打光
WIN_DAYS = 15             # 锚点后回调窗口交易日数（⑤跌破MA20清仓的观察窗口）
MA_DEVIATION_MAX = 0.30   # 买入价相对周线均线最大向上偏离：price > min(周MA20,周MA60)×1.30 不买
# 日线MA60乖离率区间过滤（V11 新增，替代旧「锚点前11天最低偏离」口径）
ANCHOR_MA60_MIN = 0.10    # 锚点乖离率下界：锚点日收盘/日线MA60-1 ≥ 10%
ANCHOR_MA60_MAX = 0.30    # 锚点乖离率上界：锚点日收盘/日线MA60-1 ≤ 30%
BUY_MA60_MIN = 0.10       # 买入乖离率下界：已关闭（条件单买入价r192本就偏低，误杀严重）
BUY_MA60_MAX = 0.20       # 买入乖离率上界：买入日收盘/日线MA60-1 ≤ 20%
WEEKLY_HIGH_THRESHOLD = 0.50   # 周线高位排除：锚点日往前10周，周线最高/最低涨幅 > 50% → 排除（防高位接盘）

# 改进开关（main 里根据 argv[5] 覆盖）：
#   fake_stop=假止盈剔除, dynamic_pos=动态仓位, weekly_filter=周线MA20>MA10排除,
#   zhaban_filter=2连板次日炸板排除, ma_deviation_filter=买入价偏离周线均线>30%排除,
#   anchor_deviation_filter=锚点乖离率10-30%过滤, buy_ma60_filter=买入乖离率10-20%过滤,
#   ma10_dead_ma20=买入日MA10死叉MA20排除, weekly_high_exclude=锚点前10周涨>50%排除
ENABLE = {"fake_stop": True, "dynamic_pos": True, "weekly_filter": False, "zhaban_filter": True, "ma_deviation_filter": False, "anchor_deviation_filter": False, "buy_ma60_filter": True, "ma10_dead_ma20": True, "weekly_high_exclude": True}
UNLIMITED = False   # 资金无限模式：所有信号都做（去掉每日上限/资金约束，只留涨停买不进）


def classify_board(code):
    """代码 → main(主板) / reg(注册制)"""
    if code.startswith("SH"):
        return "reg" if code[2:].startswith("688") else "main"
    if code.startswith("SZ"):
        return "reg" if code[2:].startswith(("300", "301")) else "main"
    return "reg"  # BJ 北证


def is_limit_up(pct_chg, board):
    """是否涨停"""
    if board == "main":
        return pct_chg >= 0.098
    return pct_chg > 0.10


def is_limit_down(pct_chg, board):
    """是否跌停"""
    if board == "main":
        return pct_chg <= -0.098
    return pct_chg < -0.10


def is_limit_day(row, board):
    """某日线行是否涨停（选股层口径：主板≥9.8%；注册制>10%且上影<3%）"""
    pc = row.get("prev_close", 0)
    if pd.isna(pc) or pc <= 0:
        return False
    pct = row["Close"] / pc - 1
    if board == "main":
        return pct >= 0.098
    us = (row["High"] - row["Close"]) / row["Close"]
    return (pct > 0.10) and (us < 0.03)


def is_zhaban_day(row, board):
    """某日线行是否炸板：盘中触及涨停价（High达阈值）但收盘未封住"""
    pc = row.get("prev_close", 0)
    if pd.isna(pc) or pc <= 0:
        return False
    pct = row["Close"] / pc - 1
    hpct = row["High"] / pc - 1
    if board == "main":
        return (hpct >= 0.098) and (pct < 0.098)
    return (hpct > 0.10) and (pct <= 0.10)


def resolve_buy(code, level, signal_time, min60, min15, daily_map):
    """算买入价+买入日。返回 (buy_price, buy_date) 或 None"""
    st = pd.Timestamp(signal_time)
    if level == "日线":
        ddf = daily_map.get(code)
        if ddf is None:
            return None
        idx = ddf.index[ddf["date"] == st].tolist()
        if not idx:
            return None
        if SIGNAL_VERSION in ("V8", "V9"):
            cur = ddf.iloc[idx[0]]
            return float(cur["Close"]), pd.Timestamp(cur["date"])  # V8/V9: 信号日(金叉/突破)收盘买入
        if idx[0] + 1 >= len(ddf):
            return None
        nxt = ddf.iloc[idx[0] + 1]
        return float(nxt["Open"]), pd.Timestamp(nxt["date"])  # V7: 次日开盘
    mdf = (min60 if level == "60分钟" else min15).get(code)
    if mdf is None:
        return None
    idx = mdf.index[mdf["dt"] == st].tolist()
    if not idx:
        return None
    cur = mdf.iloc[idx[0]]
    return float(cur["close"]), pd.Timestamp(cur["dt"])


def main():
    import sys
    global SELL_RULE
    if "--rule" in sys.argv:
        _ri = sys.argv.index("--rule")
        if _ri + 1 < len(sys.argv):
            SELL_RULE = sys.argv[_ri + 1]
    rule = get_rule(SELL_RULE)
    print(f"卖出规则子策略：{SELL_RULE}（{rule.NAME}）", flush=True)

    filter_signals = sys.argv[1].split(",") if len(sys.argv) > 1 and sys.argv[1] else None
    position_override = float(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2] else None  # 可选：单只仓位覆盖(元)，如 300000
    capital_override = float(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[3] else None   # 可选：本金覆盖(元)
    capital = capital_override if capital_override else CAPITAL
    max_daily_override = int(sys.argv[4]) if len(sys.argv) > 4 and sys.argv[4] else None   # 可选：每日上限覆盖
    max_daily = max_daily_override if max_daily_override else MAX_DAILY
    # 改进开关：argv[5] 逗号分隔，fake/dynamic/weekly/zhaban/none/all
    global UNLIMITED
    if len(sys.argv) > 5:
        flags = [f.strip() for f in sys.argv[5].split(",") if f.strip()]
        UNLIMITED = "unlimited" in flags
        imp_flags = [f for f in flags if f != "unlimited"]  # unlimited 只控资金模式，不重置改进开关
        if "none" in imp_flags or "base" in imp_flags:
            for k in ENABLE:
                ENABLE[k] = False
        elif imp_flags and "all" not in imp_flags:
            mapping = {"fake": "fake_stop", "dynamic": "dynamic_pos",
                       "weekly": "weekly_filter", "zhaban": "zhaban_filter",
                       "dev": "ma_deviation_filter", "anchor": "anchor_deviation_filter",
                       "buym60": "buy_ma60_filter", "ma10dead": "ma10_dead_ma20",
                       "weeklyhigh": "weekly_high_exclude"}
            for k in ENABLE:
                ENABLE[k] = False
            for f in imp_flags:
                if f in mapping:
                    ENABLE[mapping[f]] = True
    print("改进开关:", [k for k, v in ENABLE.items() if v], flush=True)
    # 输出文件跟随 flag：消融实验各版本独立保存，便于分别写 Redis
    global OUT
    _flag = sys.argv[5].strip() if len(sys.argv) > 5 else "all"
    if _flag not in ("none", "fake", "dynamic", "weekly", "zhaban", "all", "base"):
        _flag = "all"
    OUT = os.path.join(BASE, r"examples\strategies\limit_up_pullback\backtest", f"trades_{_flag}.pkl")
    print("加载信号 + 日线 ...", flush=True)
    sig = pd.read_pickle(SIGNALS)
    sig = sig[sig["level"] != "5分钟(做T)"].reset_index(drop=True)  # 只要主买入
    if filter_signals:
        sig = sig[sig["signal"].isin(filter_signals)].reset_index(drop=True)
        print(f"  [过滤] 仅保留信号 {filter_signals}，剩 {len(sig)} 条", flush=True)
    sig["signal_time"] = pd.to_datetime(sig["signal_time"])
    print(f"  主买入信号 {len(sig)} 条", flush=True)

    daily = pd.read_pickle(DAILY)
    daily["pct_chg"] = daily.groupby("code")["Close"].pct_change()
    daily["prev_close"] = daily.groupby("code")["Close"].shift(1)
    daily["vol_ma5"] = daily.groupby("code")["volume"].transform(lambda s: s.rolling(5).mean())
    daily_map = {c: g.reset_index(drop=True) for c, g in daily.groupby("code")}
    # 预建 date->行号 + 日期/收盘列表，避免逐日逐持仓 O(n) 布尔扫描（V10 性能优化）
    daily_idx = {c: {d: i for i, d in enumerate(g["date"])} for c, g in daily_map.items()}
    daily_dates = {c: g["date"].tolist() for c, g in daily_map.items()}
    daily_close = {c: g["Close"].tolist() for c, g in daily_map.items()}
    trading_days = sorted(daily["date"].unique())
    last_day = trading_days[-1]
    del daily

    if SIGNAL_VERSION in ("V8", "V9"):
        min60 = {}   # V8/V9 用日线SKDJ，不加载分钟数据
        min15 = {}
    else:
        print("加载分钟数据（60）...", flush=True)
        min60 = pd.read_pickle(MIN60)
        min15 = {}   # 15分钟无 2020-2026 覆盖，跳过

    print("加载周线数据（周线MA10/MA20过滤用）...", flush=True)
    weekly = pd.read_pickle(WEEKLY)
    weekly_map = {c: g.reset_index(drop=True) for c, g in weekly.groupby("code")}
    del weekly

    # 算每信号买入价+买入日
    print("解析买入价 ...", flush=True)
    orders = []  # (buy_date, buy_time, code, signal, level, buy_price)
    resolve_fail = {}   # 信号 → 解析失败数（无下一根K线/价格无效）
    for _, r in sig.iterrows():
        # 条件单信号：成交价由 signal_engine 预计算（buy_price 列），买入日=成交日
        if r["signal"] == "破0.192条件单" and pd.notna(r.get("buy_price")):
            price = float(r["buy_price"])
            ts = pd.Timestamp(r["signal_time"])
            if not np.isfinite(price) or price <= 0:
                resolve_fail[r["signal"]] = resolve_fail.get(r["signal"], 0) + 1
                continue
        else:
            res = resolve_buy(r["code"], r["level"], r["signal_time"], min60, min15, daily_map)
            if res is None or (not np.isfinite(res[0]) or res[0] <= 0):
                resolve_fail[r["signal"]] = resolve_fail.get(r["signal"], 0) + 1
                continue
            price, ts = res
        buy_date = ts.normalize()
        orders.append((buy_date, ts, r["code"], r["signal"], r["level"], price, r.get("gene", ""), r["limit_date"],
                       r.get("limit_count"), r.get("zhaban_count")))
    orders.sort(key=lambda x: (x[0], x[2]))
    print(f"  可交易订单 {len(orders)} 条，解析失败 {sum(resolve_fail.values())} 条", flush=True)

    # 逐日模拟
    cash = capital
    equity = capital          # 资金基数（本金 + 已实现盈亏），用于单仓缩放（复利）
    realized_profit = 0.0     # 累计已实现盈亏
    total_invested = 0.0      # 累计实际买入投入（含手续费），无限资金模式下收益率的分母
    positions = {}   # buy_id -> pos dict（多拨独立持仓）
    rebuy_watch = {}   # code -> 破MA10清仓后待再买回信息（仅 HAS_REBUY 子策略使用）
    buy_id = 0       # 持仓自增 id（同股多次买入不合并成本）
    trades = []      # 交易记录
    order_idx = 0
    bought_today = {}
    skip_stats = {}   # {signal: {reason: count}}
    def bump(sig, reason):
        skip_stats.setdefault(sig, {}).setdefault(reason, 0)
        skip_stats[sig][reason] += 1
    n_bought = 0
    peak_used = 0   # 峰值占用资金（当日持仓投入总额）
    equity_curve = []   # (date, equity) 逐日资金曲线

    for di_day, day in enumerate(trading_days):
        # ① 买入（动态仓位：现金×90% ÷ 当天剩余信号数，单仓上限封顶）
        n_today = 0
        j = order_idx
        while j < len(orders) and orders[j][0] == day:
            n_today += 1
            j += 1
        n_buy = 0
        while order_idx < len(orders) and orders[order_idx][0] == day:
            _, buy_time, code, sig_name, level, price, gene, limit_date, limit_count, zhaban_count = orders[order_idx]
            order_idx += 1  # 无论买不买都推进，避免当天剩余订单卡死后续
            n_today -= 1    # 当前信号已处理，剩余待处理 = n_today
            if not UNLIMITED and n_buy >= max_daily:
                bump(sig_name, "每日上限")
                continue
            # （多拨独立持仓：同一股票允许多次买入，各拨独立管理成本/卖出）
            # 涨/跌停过滤：买入时刻（下一根K线开盘价）已涨停或跌停 → 剔除
            ddf = daily_map.get(code)
            if ddf is not None:
                di = daily_idx.get(code, {}).get(day)
                if di is not None and di > 0:
                    prev_close = ddf.iloc[di - 1]["Close"]
                    if prev_close > 0:
                        chg = price / prev_close - 1
                        board = classify_board(code)
                        if is_limit_up(chg, board):
                            bump(sig_name, "涨停买不进")
                            continue  # 买入价已涨停，无法成交
                        if is_limit_down(chg, board):
                            bump(sig_name, "跌停不买")
                            continue  # 买入价已跌停，不买
            # 周线过滤：买入日所属已完成周，周线 ma20 > ma10 → 排除
            if ENABLE["weekly_filter"]:
                wdf = weekly_map.get(code)
                if wdf is not None:
                    wsub = wdf[wdf["week_start"] <= day]
                    if len(wsub):
                        lw = wsub.iloc[-1]
                        if pd.notna(lw["ma20"]) and pd.notna(lw["ma10"]) and lw["ma20"] > lw["ma10"]:
                            bump(sig_name, "周线MA20>MA10")
                            continue
            # 锚点质量过滤：2连板及以上（前1天涨停）+ 次日炸板 → 排除
            if ENABLE["zhaban_filter"]:
                ddf2 = daily_map.get(code)
                if ddf2 is not None:
                    ii = daily_idx.get(code, {}).get(pd.Timestamp(limit_date))
                    if ii is not None:
                        bd = classify_board(code)
                        if ii > 0 and is_limit_day(ddf2.iloc[ii - 1], bd) \
                                and ii + 1 < len(ddf2) and is_zhaban_day(ddf2.iloc[ii + 1], bd):
                            bump(sig_name, "2连板次日炸板")
                            continue
            # 周线均线偏离过滤：买入价高于 min(周MA20,周MA60)×(1+30%) → 排除（防追高）
            if ENABLE["ma_deviation_filter"]:
                wdf = weekly_map.get(code)
                if wdf is not None:
                    wsub = wdf[wdf["week_start"] <= day]
                    if len(wsub):
                        lw = wsub.iloc[-1]
                        w20 = lw["ma20"]; w60 = lw["ma60"]
                        if pd.notna(w20) and pd.notna(w60):
                            base_ma = min(w20, w60)
                            if base_ma > 0 and price / base_ma - 1 > MA_DEVIATION_MAX:
                                bump(sig_name, "偏离周线均线>30%")
                                continue
            # 锚点乖离率过滤：锚点日收盘/日线MA60-1 ∈ [10%,30%]，超界作废（V11 替代旧「前11天最低偏离」口径）
            if ENABLE["anchor_deviation_filter"]:
                ddf3 = daily_map.get(code)
                if ddf3 is not None:
                    ai = daily_idx.get(code, {}).get(pd.Timestamp(limit_date))
                    if ai is not None:
                        a_close = ddf3.iloc[ai]["Close"]
                        a_ma60 = ddf3.iloc[ai]["ma60"]
                        if pd.notna(a_ma60) and a_ma60 > 0:
                            a_dev = a_close / a_ma60 - 1
                            if a_dev < ANCHOR_MA60_MIN or a_dev > ANCHOR_MA60_MAX:
                                bump(sig_name, "锚点乖离率超界")
                                continue
            # 买入乖离率过滤：买入日收盘/日线MA60-1 ≤ 20%（防高位追高）。下限已关闭（条件单买入价r192本就偏低）
            if ENABLE["buy_ma60_filter"]:
                ddf4 = daily_map.get(code)
                if ddf4 is not None:
                    bdi = daily_idx.get(code, {}).get(day)
                    if bdi is not None:
                        b_ma60 = ddf4.iloc[bdi]["ma60"]
                        if pd.notna(b_ma60) and b_ma60 > 0:
                            b_dev = price / b_ma60 - 1
                            if b_dev > BUY_MA60_MAX:
                                bump(sig_name, "买入乖离率超界")
                                continue
            # 买入日均线过滤：MA10 < MA20（中期死叉）→ 排除（防接飞刀）
            if ENABLE["ma10_dead_ma20"]:
                ddf5 = daily_map.get(code)
                if ddf5 is not None:
                    bdi = daily_idx.get(code, {}).get(day)
                    if bdi is not None:
                        b_ma10 = ddf5.iloc[bdi]["ma10"]
                        b_ma20 = ddf5.iloc[bdi]["ma20"]
                        if pd.notna(b_ma10) and pd.notna(b_ma20) and b_ma10 < b_ma20:
                            bump(sig_name, "MA10死叉MA20")
                            continue
            # 周线高位排除：锚点日往前10周，周线最高/最低涨幅 > 50% → 排除（防高位接盘）
            if ENABLE["weekly_high_exclude"]:
                ddf6 = daily_map.get(code)
                if ddf6 is not None:
                    ai = daily_idx.get(code, {}).get(pd.Timestamp(limit_date))
                    if ai is not None:
                        we_pos = ddf6.index[(ddf6["is_week_end"]) & (ddf6["date"] <= pd.Timestamp(limit_date))].tolist()
                        if len(we_pos) >= 10:
                            seg = ddf6.iloc[we_pos[-10]:ai + 1]
                            wh = seg["week_high"].max()
                            wl = seg["week_low"].min()
                            if pd.notna(wh) and pd.notna(wl) and wl > 0 and wh / wl - 1 > WEEKLY_HIGH_THRESHOLD:
                                bump(sig_name, "周线高位")
                                continue
            # 仓位：资金无限(每只固定3万) vs 动态分配 vs 原版复利
            if UNLIMITED:
                amt = MIN_AMOUNT   # 资金无限：每只股固定买入3万，总资金不受限
            elif ENABLE["dynamic_pos"]:
                cap = position_override if position_override else 200000
                amt = min(cash * (1 - CASH_BUFFER) / (n_today + 1), cap)
            else:
                base_amt = position_override if position_override else POSITION.get(sig_name, 50000)
                amt = base_amt
            if not UNLIMITED:
                if amt <= 0 or cash < amt * (1 + FEE):
                    bump(sig_name, "资金不足")
                    continue
                if amt < 30000:    # 每只股最少买入3万元，不足放弃
                    bump(sig_name, "不足3万")
                    continue
            shares = amt / price
            if shares < 100:   # 兜底：不足一手(100股)
                bump(sig_name, "不足一手")
                continue
            cash -= amt * (1 + FEE)
            total_invested += amt * (1 + FEE)
            buy_id += 1
            # ⑤ 跌破MA20清仓截止日：锚点后 WIN_DAYS 个交易日
            dts = daily_dates.get(code, [])
            li = daily_idx.get(code, {}).get(pd.Timestamp(limit_date))
            ma20_deadline = dts[li + WIN_DAYS] if (li is not None and li + WIN_DAYS < len(dts)) else None
            positions[buy_id] = {
                "buy_id": buy_id, "code": code, "signal": sig_name, "level": level, "gene": gene,
                "limit_count": limit_count, "zhaban_count": zhaban_count,
                "limit_date": limit_date, "ma20_deadline": ma20_deadline,
                "buy_date": day, "buy_time": buy_time, "buy_price": price, "amount": amt,
                "shares": shares, "total_shares": shares, "highest": price,
                "high3": [],
                **rule.init_fields(),
            }
            n_buy += 1
            n_bought += 1
        used = sum(p["shares"] * p["buy_price"] for p in positions.values())
        peak_used = max(peak_used, used)

        # ② 持仓检查（每日更新最高价/近3日High，买入当天跳过卖出判定）
        for bid in list(positions.keys()):
            pos = positions[bid]
            code = pos["code"]
            ddf = daily_map.get(code)
            if ddf is None:
                continue
            i = daily_idx.get(code, {}).get(day)
            if i is None:
                continue
            row = ddf.iloc[i]
            # 更新最高价 + 近3日High窗口（含买入当天）
            high = float(row["High"])
            pos["highest"] = max(pos["highest"], high)
            highs = pos["high3"]
            highs.append(high)
            if len(highs) > 3:
                highs = highs[-3:]
            pos["high3"] = highs

            if pos["buy_date"] == day:
                continue  # 买入当天不判定（日线Low含买入前时段，会误判）

            sell_shares, price, reason = rule.check_position(pos, row, day)
            if sell_shares is None or sell_shares <= 0:
                continue
            # 全清型（rule.CLEAR_REASONS）卖出全部剩余；锁利/减半已在 check_position 内按100股取整
            if reason in rule.CLEAR_REASONS:
                sell_shares = pos["shares"]
            pos["shares"] -= sell_shares
            sell_amount = sell_shares * price * (1 - FEE)
            cash += sell_amount
            cost = sell_shares * pos["buy_price"] * (1 + FEE)
            profit = sell_amount - cost
            realized_profit += profit
            equity = capital + realized_profit
            trades.append({
                "buy_id": pos["buy_id"], "code": code, "signal": pos["signal"], "level": pos["level"], "gene": pos.get("gene", ""),
                "limit_count": pos.get("limit_count"), "zhaban_count": pos.get("zhaban_count"),
                "buy_date": pos["buy_date"], "buy_time": pos["buy_time"], "buy_price": round(pos["buy_price"], 3),
                "sell_date": day, "sell_price": round(float(price), 3),
                "sell_ratio": round(sell_shares / pos["total_shares"], 3),
                "amount": pos["amount"],
                "profit": round(float(profit), 2), "hold_days": (day - pos["buy_date"]).days,
                "reason": reason,
            })
            if pos["shares"] <= 1e-9:
                if rule.HAS_REBUY and reason == rule.REBUY_REASON:
                    if code in rebuy_watch:
                        rebuy_watch[code]["total_sold"] += pos["total_shares"]
                        rebuy_watch[code]["clear_ma10"] = float(row.get("ma10"))
                    else:
                        rebuy_watch[code] = {
                            "total_sold": pos["total_shares"], "clear_ma10": float(row.get("ma10")),
                            "signal": pos["signal"], "level": pos["level"], "gene": pos.get("gene", ""),
                            "limit_count": pos.get("limit_count"), "zhaban_count": pos.get("zhaban_count"),
                            "limit_date": pos.get("limit_date"),
                        }
                del positions[bid]

        # ④' 再买回（仅 HAS_REBUY 子策略）：破MA10清仓后，收盘站上MA10 且（开盘价>清仓日MA10 或 MA10>清仓日MA10）→ 买回累计卖出量一半
        if rule.HAS_REBUY:
            for code in list(rebuy_watch.keys()):
                ddf2 = daily_map.get(code)
                if ddf2 is None:
                    continue
                ri = daily_idx.get(code, {}).get(day)
                if ri is None:
                    continue
                rrow = ddf2.iloc[ri]
                rclose = float(rrow["Close"]); rma10 = rrow.get("ma10")
                if pd.isna(rma10):
                    continue
                w = rebuy_watch[code]
                ropen = float(rrow["Open"])
                if rclose > rma10:  # 前提：收盘站上MA10（未跌破）
                    cond_open = ropen > w["clear_ma10"]            # 开盘价突破清仓时MA10
                    cond_ma10 = rma10 > w["clear_ma10"]            # MA10创新高
                    if cond_open or cond_ma10:
                        buy_px = ropen if (cond_open and not cond_ma10) else rclose
                        rsh = int(w["total_sold"] // 2 // 100) * 100
                        if rsh >= 100:
                            amt = rsh * buy_px
                            if UNLIMITED or cash >= amt * (1 + FEE):
                                cash -= amt * (1 + FEE)
                                total_invested += amt * (1 + FEE)
                                buy_id += 1
                                positions[buy_id] = {
                                    "buy_id": buy_id, "code": code, "signal": w["signal"], "level": w["level"], "gene": w["gene"],
                                    "limit_count": w["limit_count"], "zhaban_count": w["zhaban_count"],
                                    "limit_date": w["limit_date"], "ma20_deadline": None,
                                    "buy_date": day, "buy_time": None, "buy_price": buy_px, "amount": amt,
                                    "shares": rsh, "total_shares": rsh, "highest": buy_px,
                                    "high3": [],
                                    **rule.init_fields(),
                                }
                                n_bought += 1
                        del rebuy_watch[code]

        # 记录当日资金：现金 + 持仓市值（按当日收盘价；停牌股沿用最近收盘价，避免归0）
        mv = 0.0
        for _bid, pos in positions.items():
            c = pos["code"]
            ddf = daily_map.get(c)
            if ddf is not None:
                dts = daily_dates.get(c)
                if dts:
                    ci = bisect_right(dts, day) - 1
                    if ci >= 0:
                        mv += pos["shares"] * daily_close[c][ci]
        equity_curve.append((day, cash, mv))
        if di_day % 200 == 0:
            print(f"  [进度] {di_day}/{len(trading_days)}天 持仓{len(positions)} 现金{cash:.0f} 已买{n_bought}", flush=True)

    # ③ 到期平仓
    for bid in list(positions.keys()):
        pos = positions[bid]
        code = pos["code"]
        ddf = daily_map.get(code)
        idx = ddf.index[ddf["date"] == last_day].tolist()
        if not idx:
            continue
        price = ddf.iloc[idx[0]]["Close"]
        sell_amount = pos["shares"] * price * (1 - FEE)
        cash += sell_amount
        cost = pos["shares"] * pos["buy_price"] * (1 + FEE)
        profit = sell_amount - cost
        realized_profit += profit
        equity = capital + realized_profit
        trades.append({
            "buy_id": pos["buy_id"], "code": code, "signal": pos["signal"], "level": pos["level"],
            "limit_count": pos.get("limit_count"), "zhaban_count": pos.get("zhaban_count"),
            "buy_date": pos["buy_date"], "buy_time": pos["buy_time"], "buy_price": round(pos["buy_price"], 3),
            "sell_date": last_day, "sell_price": round(float(price), 3),
            "sell_ratio": round(pos["shares"] / pos["total_shares"], 3), "amount": pos["amount"],
            "profit": round(float(profit), 2), "hold_days": (last_day - pos["buy_date"]).days,
            "reason": "到期平仓",
        })
        del positions[bid]

    # 保存资金曲线
    equity_df = pd.DataFrame(equity_curve, columns=["date", "cash", "mv"])
    equity_df["equity"] = equity_df["cash"] + equity_df["mv"]
    eq_out = os.path.join(os.path.dirname(OUT), f"equity_curve_{_flag}.pkl")
    equity_df.to_pickle(eq_out)
    print(f"  资金曲线 {len(equity_df)} 个交易日 → {eq_out}")

    # 统计
    td = pd.DataFrame(trades)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    td.to_pickle(OUT)

    print(f"\n完成：交易 {len(td)} 笔，买入 {n_bought} 次，期末现金 {cash:.0f}，资金基数 {equity:.0f}")
    print(f"  订单 {len(orders)} → 买入 {n_bought} 次，峰值占用 {peak_used:.0f}/{capital}")
    if resolve_fail:
        print(f"  解析失败 {resolve_fail}")
    if skip_stats:
        print("  跳过原因（按信号）:")
        for s in sorted(skip_stats):
            print(f"    {s}: {skip_stats[s]}")
    if len(td):
        total_profit = td["profit"].sum()
        denom = total_invested if UNLIMITED else capital
        denom_label = f"实际投入{total_invested:,.0f}" if UNLIMITED else f"本金{capital:,.0f}"
        print(f"  总盈亏 {total_profit:+,.0f}  收益率 {total_profit/denom:+.2%}（分母：{denom_label}）")
        # 按完整买入（buy_id 聚合）统计整体胜率/盈亏比
        buy_profit = td.groupby("buy_id")["profit"].sum()
        n_buy = len(buy_profit)
        win_buy = int((buy_profit > 0).sum())
        print(f"  按完整买入：{n_buy} 次，胜率 {win_buy/n_buy:.1%}（{win_buy}/{n_buy}）")
        wp = buy_profit[buy_profit > 0]; lp = buy_profit[buy_profit <= 0]
        if len(wp) and len(lp):
            print(f"    盈利平均 {wp.mean():+,.0f} / 亏损平均 {lp.mean():+,.0f} / 盈亏比 {wp.mean()/abs(lp.mean()):.2f}")
        print(f"    平均每次买入 {buy_profit.mean():+,.0f}")
        win = td[td["profit"] > 0]
        print(f"  按卖出笔（参考）：{len(td)} 笔，胜率 {len(win)/len(td):.1%}，平均单笔 {td['profit'].mean():+,.0f}  平均持有 {td['hold_days'].mean():.1f} 天")
        print("  卖出原因分布:")
        print(td.groupby("reason").size().to_string())
        print("  信号分布:")
        print(td.groupby("signal").size().to_string())
        if "limit_count" in td.columns and len(td):
            bdf = td.groupby("buy_id").agg(profit=("profit", "sum"), limit_count=("limit_count", "first")).reset_index()
            g = bdf.groupby("limit_count")
            cnt = g.size()
            wr = g["profit"].apply(lambda s: (s > 0).mean())
            tot = g["profit"].sum()
            print("  按锚点前11天涨停数分组(完整买入):")
            for k in sorted(cnt.index):
                print(f"    涨停数={k}: 次数{cnt[k]} 胜率{wr[k]:.1%} 盈亏{tot[k]:+,.0f}")
    print(f"  已保存 → {OUT}")


if __name__ == "__main__":
    main()

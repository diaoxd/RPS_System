# -*- coding: utf-8 -*-
"""
导出选股明细（候选股 + 标识涨停日期）供核对通达信

读 candidates.pkl + 日线数据，为每只候选计算辅助列：
  涨停日涨幅、涨停日收盘价、前11天最低点、追高涨幅、断板日验证

核对要点：
  ① 涨停日涨幅% —— 这天是否真是涨停（主板≥9.8% / 创业科创北证>10%）
  ② 追高涨幅%   —— 涨停日收盘 相对 前11天最低点 的涨幅，应 ≤35%（>35%已被剔除）
  ③ 断板日      —— 下一天应「非涨停」（连板中间日已被跳过）

用法：
    cd c:/tool/RPS市场分析系统
    PYTHONIOENCODING=utf-8 python bt_framework/examples/strategies/limit_up_pullback/select/export_candidates.py
"""
import os
import re
import sys
from datetime import datetime

import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")

BASE = r"c:\tool\RPS市场分析系统\bt_framework"
CAND = os.path.join(BASE, r"examples\strategies\limit_up_pullback\select\candidates.pkl")
DAILY = os.path.join(BASE, r"data\stock_daily_enhanced.pkl")
NAME_JS = r"c:\tool\RPS市场分析系统\回测\display\kline-web\js\data\stock-name-dictionary.js"
REPORTS = r"c:\tool\RPS市场分析系统\reports"

CHASE_HIGH_PCT = 0.35


def classify_board(code):
    """代码 → main(主板10%) / reg(注册制>10%放宽)"""
    if code.startswith("SH"):
        return "reg" if code[2:].startswith("688") else "main"
    if code.startswith("SZ"):
        return "reg" if code[2:].startswith(("300", "301")) else "main"
    return "reg"  # BJ 北证


def is_limit(d, idx, board):
    """idx 这天是否涨停（与 select_stocks.py 同口径）"""
    if idx < 1:
        return False
    pct = d["Close"].iloc[idx] / d["Close"].iloc[idx - 1] - 1
    if board == "main":
        return pct >= 0.098
    up_shadow = (d["High"].iloc[idx] - d["Close"].iloc[idx]) / d["Close"].iloc[idx]
    return pct > 0.10 and up_shadow < 0.03


def strip_code(code):
    return code[2:] if code[:2] in ("SH", "SZ", "BJ") else code


def main():
    cand = pd.read_pickle(CAND)
    print(f"候选 {len(cand)} 条")

    daily = pd.read_pickle(DAILY)
    daily = daily[daily["date"] >= pd.Timestamp("2024-10-01")]
    daily_map = {c: g.reset_index(drop=True) for c, g in daily.groupby("code")}
    del daily

    # 名称字典
    name_map = {}
    try:
        with open(NAME_JS, encoding="utf-8") as f:
            name_map = dict(re.findall(r"'(\d{6})'\s*:\s*'([^']*)'", f.read()))
    except Exception as e:
        print(f"[警告] 名称字典读取失败: {e}")

    rows = []
    for i, r in cand.iterrows():
        code = r["code"]
        limit_date = r["limit_date"]
        d = daily_map.get(code)
        if d is None:
            continue
        idx = d.index[d["date"] == limit_date].tolist()
        if not idx:
            continue
        idx = idx[0]
        board = classify_board(code)

        pct_chg = d["Close"].iloc[idx] / d["Close"].iloc[idx - 1] - 1 if idx >= 1 else None
        close = d["Close"].iloc[idx]
        lo11 = d["Low"].iloc[max(0, idx - 11):idx].min()
        chase = close / lo11 - 1

        # 下一天是否涨停（断板日验证）
        if idx + 1 < len(d):
            next_limit = is_limit(d, idx + 1, board)
            next_date = d["date"].iloc[idx + 1]
        else:
            next_limit = None
            next_date = None

        rows.append({
            "序号": None,  # 排序后填
            "股票代码": strip_code(code),
            "股票名称": name_map.get(strip_code(code), ""),
            "标识涨停日期": limit_date.strftime("%Y-%m-%d"),
            "涨停日涨幅%": round(pct_chg * 100, 2) if pct_chg is not None else None,
            "涨停日收盘价": round(close, 3),
            "前11天最低价": round(lo11, 3),
            "追高涨幅%": round(chase * 100, 2),
            "追高是否≤35%": "是" if chase <= CHASE_HIGH_PCT else "❌超35%",
            "下一天是否涨停": ("" if next_limit is None else ("涨停" if next_limit else "非涨停")),
            "断板日验证": ("" if next_limit is None else ("✅正常" if not next_limit else "❌连板中间日")),
            "涨停基因": r["gene"],
            "回调档位": r["tier"],
        })

    df = pd.DataFrame(rows).sort_values(["标识涨停日期", "股票代码"]).reset_index(drop=True)
    df["序号"] = range(1, len(df) + 1)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = os.path.join(REPORTS, f"涨停回调_选股明细核对_{ts}.xlsx")

    with pd.ExcelWriter(out, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name="选股明细", index=False)

        # 汇总
        summary = pd.DataFrame({
            "项目": ["候选总数", "股票数", "single基因", "double基因",
                     "shallow档", "mid档", "deep档",
                     "追高超35%(异常)", "连板中间日(异常)", "涨停日范围"],
            "数值": [
                len(df),
                df["股票代码"].nunique(),
                (df["涨停基因"] == "single").sum(),
                (df["涨停基因"] == "double").sum(),
                (df["回调档位"] == "shallow").sum(),
                (df["回调档位"] == "mid").sum(),
                (df["回调档位"] == "deep").sum(),
                (df["追高是否≤35%"] == "❌超35%").sum(),
                (df["断板日验证"] == "❌连板中间日").sum(),
                f"{df['标识涨停日期'].min()} ~ {df['标识涨停日期'].max()}",
            ],
        })
        summary.to_excel(writer, sheet_name="汇总", index=False)

    print(f"导出完成 → {out}")
    print(f"候选 {len(df)} 条 / {df['股票代码'].nunique()} 只股票")
    print(f"  基因: {df['涨停基因'].value_counts().to_dict()}")
    print(f"  档位: {df['回调档位'].value_counts().to_dict()}")
    print(f"  异常项: 追高超35% {(df['追高是否≤35%']=='❌超35%').sum()} 条, "
          f"连板中间日 {(df['断板日验证']=='❌连板中间日').sum()} 条")


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""
将回测 Excel 导出为 kline-web 可用的 JS 数据文件。

用法:
    cd c:/tool/RPS市场分析系统

    # 自动匹配最新回测Excel
    python bt_framework/examples/export_backtest_for_kline.py

    # 指定Excel路径
    python bt_framework/examples/export_backtest_for_kline.py reports/回测交易记录_策略B_2025-01-02_2025-12-31.xlsx
"""
import glob
import json
import os
import sys
from collections import defaultdict

import pandas as pd

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _PROJECT_ROOT)

OUTPUT_JS = os.path.join(_PROJECT_ROOT, "回测", "display", "kline-web", "js", "data", "backtest-trades.js")
OUTPUT_JSON = os.path.join(_PROJECT_ROOT, "回测", "display", "kline-web", "js", "data", "backtest-trades.json")
OUTPUT_STOCK_LIST_JS = os.path.join(_PROJECT_ROOT, "回测", "display", "kline-web", "js", "data", "strategy-b-stocks.js")
STOCK_NAME_DICT_JS = os.path.join(_PROJECT_ROOT, "回测", "display", "kline-web", "js", "data", "stock-name-dictionary.js")
INDEX_HTML = os.path.join(_PROJECT_ROOT, "回测", "display", "kline-web", "index.html")

# 原因编码 → 中文描述映射
BUY_REASON_MAP = {
    "F1+F2+F3": "均线趋势+涨停基因+CROSS(C,MA5)",
    "均线多头+涨停基因+5日线上": "均线趋势+涨停基因+CROSS(C,MA5)",
    "回调上穿MA5+涨停箱体支撑": "回调上穿MA5+涨停箱体支撑",
    "CROSS(C,MA5)": "CROSS(C,MA5)金叉买入",
    # 分层仓位管理 — 买入/回补
    "箱体突破": "涨停箱体突破买入",
    "ma5_recovery": "MA5回补(30%)",
    "ma20_recovery_4pct": "MA20收复加仓(40%)",
    "ma20_recovery_1pct": "MA20收复加仓(10%)",
}

BUY_REASON_DETAIL = {
    "F1+F2+F3": {
        "F1 均线趋势": "MA60斜率>0, MA20/MA30至少一个>0, MA5斜率>=0",
        "F2 涨停基因": "近20日内有过涨停（涨幅≥9.8%）",
        "F3 CROSS(C,MA5)": "收盘价上穿MA5，MA5斜率确认，允许次日延迟买入",
    },
    "均线多头+涨停基因+5日线上": {
        "F1 均线趋势": "MA60斜率>0, MA20/MA30至少一个>0, MA5斜率>=0",
        "F2 涨停基因": "近20日内有过涨停（涨幅≥9.8%）",
        "F3 CROSS(C,MA5)": "收盘价上穿MA5，MA5斜率确认，允许次日延迟买入",
    },
    "回调上穿MA5+涨停箱体支撑": {
        "均线支撑": "MA20或MA30斜率向上，中期趋势确立",
        "回调上穿": "收盘价由下向上突破MA5，且MA5斜率非负，回调结束信号",
        "箱体区间": "买入价位于近120日最大涨停箱体区间内",
    },
    "箱体突破": {
        "策略": "涨停箱体突破(第1~3涨停K线最高价上穿)",
        "仓位管理": "分层仓位管理(利润+K线+MA5/MA20)",
    },
    "ma5_recovery": {
        "触发条件": "前日MA5破位卖出后, 今日收盘>MA5且MA5上翘",
        "仓位": "买回原始仓位30%",
        "规则": "仅破位后第二天一次机会",
    },
    "ma20_recovery_4pct": {
        "触发条件": "前日跌破MA20, 今日阳包+站上MA5+MA5上翘+MA20上翘",
        "仓位": "买回原始仓位40%",
        "规则": "仅跌破MA20后第二天一次机会",
    },
    "ma20_recovery_1pct": {
        "触发条件": "前日跌破MA20, 今日阳包+MA20上翘(未站上MA5)",
        "仓位": "买回原始仓位10%",
        "规则": "仅跌破MA20后第二天一次机会",
    },
}

SELL_REASON_MAP = {
    "signal": "PROT_ADJ移动止盈",
    "stop_loss": "-10%固定止损",
    "trailing": "PROT_ADJ移动止盈",
    "profit_lock_10pct": "保10%利润",
    "profit_lock_5pct": "保5%利润",
    "prot_adj_10pct": "PROT_ADJ止盈(>10%)",
    "flash_crash": "四天急跌5%止盈",
    "entry_low_stop": "跌破买入日最低价止损",
    # 分层仓位管理 — 卖出
    "profit_10pct": "利润+10%减仓10%",
    "profit_20pct": "利润+20%减仓10%",
    "profit_30pct": "利润+30%减仓10%",
    "long_upper_shadow": "长上影线减仓30%",
    "bearish_engulfing": "大阴包阳减仓30%",
    "ma5_break": "MA5破位减仓30%",
    "ma20_clear": "MA20最终清仓",
}

SELL_REASON_DETAIL = {
    "signal": "收盘价跌破PROT_ADJ修正止盈线，触发移动止盈",
    "trailing": "收盘价跌破PROT_ADJ修正止盈线，触发移动止盈",
    "stop_loss": "亏损达到-10%固定止损线，强制平仓",
    "profit_lock_10pct": "浮盈曾≥10%，盘中最低价跌破10%利润线但未破PROT_ADJ，保10%利润卖出",
    "profit_lock_5pct": "浮盈曾≥5%，PROT_ADJ利润不足5%且收盘利润≤5%，保5%利润卖出",
    "prot_adj_10pct": "浮盈曾≥10%且PROT_ADJ已高于10%利润线，收盘跌破PROT_ADJ，更大获利卖出",
    "flash_crash": "四天内最高价累计跌幅≥5%，触发急跌止盈",
    "entry_low_stop": "收盘价跌破买入当日最低价，触发买入日最低价止损",
    # 分层仓位管理 — 卖出
    "profit_10pct": "收盘价≥买入成本×1.10, 卖出原始仓位10%, 每层只触发一次",
    "profit_20pct": "收盘价≥买入成本×1.20, 卖出原始仓位10%, 每层只触发一次",
    "profit_30pct": "收盘价≥买入成本×1.30, 卖出原始仓位10%, 每层只触发一次",
    "long_upper_shadow": "上影线>实体×2且上影线/Close>3%, 卖出原始仓位30%, 互斥只触发一次",
    "bearish_engulfing": "前阳后阴, 今阴实体包前阳实体, 卖出原始仓位30%, 互斥只触发一次",
    "ma5_break": "收盘价<MA5, 卖出原始仓位≤30%, 只触发一次后进入回补观察",
    "ma20_clear": "剩余仓位≤原始10%且收盘<MA20, 卖出全部剩余仓位",
}


def _map_reason(raw, mapping, default=None):
    """将原因编码映射为中文描述"""
    if not raw:
        return default or raw
    return mapping.get(raw, raw)


def _classify_trade(raw_buy_reason, raw_sell_reason, buy_reason_text, sell_reason_text):
    """根据原因编码和中文描述，返回 (buy_sub_type, sell_sub_type)

    buy  → 初始买入
    add  → 加仓/回补
    sell → 全部清仓
    sub  → 部分减仓
    """
    # 买入分类：优先用编码，其次用中文关键词
    buy_add_codes = {"ma5_recovery", "ma20_recovery_4pct", "ma20_recovery_1pct"}
    if raw_buy_reason in buy_add_codes:
        buy_sub = "add"
    elif "回补" in buy_reason_text or "加仓" in buy_reason_text:
        buy_sub = "add"
    else:
        buy_sub = "buy"

    # 卖出分类：优先用编码，其次用中文关键词
    sell_sub_codes = {
        "profit_10pct", "profit_20pct", "profit_30pct",
        "long_upper_shadow", "bearish_engulfing",
        "ma5_break",
    }
    sell_clear_codes = {"ma20_clear"}
    if raw_sell_reason in sell_sub_codes:
        sell_sub = "sub"
    elif raw_sell_reason in sell_clear_codes:
        sell_sub = "sell"
    elif "减仓" in sell_reason_text:
        sell_sub = "sub"
    elif "清仓" in sell_reason_text:
        sell_sub = "sell"
    else:
        sell_sub = "sell"

    return buy_sub, sell_sub


def main():
    # 确定 Excel 路径：命令行指定 > 自动匹配最新
    if len(sys.argv) > 1:
        excel_path = sys.argv[1]
        if not os.path.isabs(excel_path):
            excel_path = os.path.join(_PROJECT_ROOT, excel_path)
    else:
        reports_dir = os.path.join(_PROJECT_ROOT, "reports")
        patterns = [
            os.path.join(reports_dir, "回测交易记录_*.xlsx"),
            os.path.join(reports_dir, "引擎回测_*.xlsx"),
        ]
        candidates = []
        for pat in patterns:
            candidates.extend(glob.glob(pat))
        if not candidates:
            print("未找到回测Excel，请指定路径")
            print("用法: python bt_framework/examples/export_backtest_for_kline.py <Excel路径>")
            sys.exit(1)
        excel_path = max(candidates, key=os.path.getmtime)
        print(f"自动匹配最新: {os.path.basename(excel_path)}")

    print(f"读取: {excel_path}")
    df = pd.read_excel(excel_path, sheet_name="交易明细")
    print(f"读取 {len(df)} 笔交易记录")

    # 从原始交易记录 sheet 读取买入原因编码
    buy_reason_map = {}  # (code, date) → raw_reason
    try:
        df_raw = pd.read_excel(excel_path, sheet_name="原始交易记录")
        for _, rrow in df_raw.iterrows():
            if str(rrow["方向"]).strip() == "buy":
                rcode = str(rrow["代码"]).strip().zfill(6)
                rdate = str(rrow["日期"]).strip()
                buy_reason_map[(rcode, rdate)] = str(rrow["原因"]).strip()
        print(f"  从原始交易记录加载 {len(buy_reason_map)} 笔买入原因编码")
    except Exception as e:
        print(f"  无法读取原始交易记录: {e}")

    # 按股票代码分组，先收集所有原始行
    raw_trades_by_code = defaultdict(list)  # code → [(buy_key, sell_entry)]
    for _, row in df.iterrows():
        code = str(row["股票代码"]).strip().zfill(6)
        buy_date = str(row["买入日期"]).strip()
        sell_date = str(row["卖出日期"]).strip()
        buy_price = float(row["买入价"])
        sell_price = float(row["卖出价"])
        hold_days = int(row["持仓天数"])
        pnl_pct = float(row["收益率%"])
        matched_shares = int(row.get("匹配股数", 0) or 0)

        code_lookup = code.zfill(6)
        date_lookup = str(buy_date).strip()
        raw_buy_reason = buy_reason_map.get(
            (code_lookup, date_lookup),
            str(row.get("买入原因编码", row.get("买入原因", "箱体突破"))).strip()
        )
        raw_sell_reason = str(row["卖出原因"]).strip()

        buy_reason = _map_reason(raw_buy_reason, BUY_REASON_MAP)
        sell_reason = _map_reason(raw_sell_reason, SELL_REASON_MAP)
        buy_sub, sell_sub = _classify_trade(raw_buy_reason, raw_sell_reason, buy_reason, sell_reason)

        # 买入详解
        raw_buy_detail = row.get("买入原因详解", "")
        if raw_buy_detail and str(raw_buy_detail).startswith("{"):
            try:
                buy_detail = json.loads(str(raw_buy_detail))
            except Exception:
                buy_detail = BUY_REASON_DETAIL.get(raw_buy_reason, {})
        else:
            buy_detail = BUY_REASON_DETAIL.get(raw_buy_reason, {})
        sell_detail = SELL_REASON_DETAIL.get(raw_sell_reason, raw_sell_reason)

        # 买入唯一键：同日期+同价格+同原因=同一笔买入
        buy_key = (buy_date, buy_price, buy_sub, raw_buy_reason)

        raw_trades_by_code[code].append({
            "buy_key": buy_key,
            "buy_date": buy_date,
            "buy_price": buy_price,
            "buy_reason": buy_reason,
            "buy_sub": buy_sub,
            "buy_detail": buy_detail,
            "raw_buy_reason": raw_buy_reason,
            "sell_date": sell_date,
            "sell_price": sell_price,
            "sell_reason": sell_reason,
            "sell_sub": sell_sub,
            "sell_detail": sell_detail,
            "pnl_pct": pnl_pct,
            "hold_days": hold_days,
            "matched_shares": matched_shares,
        })

    # 合并未平仓的买入（回补/加仓等尚未卖出的仓位）
    try:
        df_open = pd.read_excel(excel_path, sheet_name="未平仓")
        open_count = 0
        for _, orow in df_open.iterrows():
            ocode = str(orow["股票代码"]).strip().zfill(6)
            obuy_date = str(orow["买入日期"]).strip()
            obuy_price = float(orow["买入价"])
            oremaining = int(orow["剩余股数"] or 0)

            if oremaining <= 0:
                continue

            # 查找买入原因
            oraw_buy_reason = buy_reason_map.get(
                (ocode, obuy_date),
                "箱体突破"
            )
            obuy_reason = _map_reason(oraw_buy_reason, BUY_REASON_MAP)
            obuy_sub, _ = _classify_trade(oraw_buy_reason, "", obuy_reason, "")
            obuy_detail = BUY_REASON_DETAIL.get(oraw_buy_reason, {})

            # 买入唯一键
            obuy_key = (obuy_date, obuy_price, obuy_sub, oraw_buy_reason)

            # 作为无卖出的买入记录加入
            raw_trades_by_code[ocode].append({
                "buy_key": obuy_key,
                "buy_date": obuy_date,
                "buy_price": obuy_price,
                "buy_reason": obuy_reason,
                "buy_sub": obuy_sub,
                "buy_detail": obuy_detail,
                "raw_buy_reason": oraw_buy_reason,
                "sell_date": None,
                "sell_price": 0,
                "sell_reason": "",
                "sell_sub": "",
                "sell_detail": "",
                "pnl_pct": 0,
                "hold_days": 0,
                "matched_shares": 0,
                "_open_remaining": oremaining,
            })
            open_count += 1
        print(f"  从未平仓加载 {open_count} 笔持仓")
    except Exception as e:
        print(f"  无法读取未平仓: {e}")

    # 构建最终数据结构：买入去重
    trades_by_code = {}
    for code, rows in raw_trades_by_code.items():
        # 按 buy_key 分组
        buy_groups = defaultdict(list)
        for r in rows:
            buy_groups[r["buy_key"]].append(r)

        daily = []
        for buy_key, group in buy_groups.items():
            buy_date, buy_price, buy_sub, raw_buy_reason = buy_key
            # 总股数 = 已平仓匹配股数 + 未平仓剩余股数
            total_original_shares = sum(r["matched_shares"] for r in group) + sum(r.get("_open_remaining", 0) for r in group)
            first = group[0]

            # 唯一买入点
            buy_entry = {
                "date": buy_date,
                "price": buy_price,
                "type": "buy",
                "sub_type": buy_sub,
                "reason": first["buy_reason"],
                "reason_detail": first["buy_detail"],
                "total_shares": total_original_shares,
            }
            if isinstance(first["buy_detail"], dict) and "candle_date" in first["buy_detail"]:
                buy_entry["box_info"] = first["buy_detail"]

            daily.append(buy_entry)

            # 所有卖出点（跳过无卖出的未平仓记录）
            # 每个卖出附带 buy_date/buy_price 用于前端精确配对
            for r in group:
                if r["sell_date"] is None:
                    continue
                daily.append({
                    "date": r["sell_date"],
                    "price": r["sell_price"],
                    "type": "sell",
                    "sub_type": r["sell_sub"],
                    "reason": r["sell_reason"],
                    "reason_detail": r["sell_detail"],
                    "pnl_pct": r["pnl_pct"],
                    "hold_days": r["hold_days"],
                    "matched_shares": r["matched_shares"],
                    "buy_date": r["buy_date"],
                    "buy_price": r["buy_price"],
                })

        daily.sort(key=lambda x: (x["date"], 0 if x["type"] == "buy" else 1))
        trades_by_code[code] = {"daily": daily}

    print(f"涉及 {len(trades_by_code)} 只股票")

    # 导出 JS 文件（直接赋值到全局变量）
    js_content = (
        "// 自动生成，请勿手动编辑\n"
        f"// 来源: 引擎回测_V4_2024-09-01_2026-04-30.xlsx\n"
        f"// 策略: V4 — F1(严格四线开花MA5>MA10>MA20>MA60全向上)+F2(涨停20日)+F3(CROSS(C,MA5))+卖出:PROT_ADJ下穿+买入日最低价止损\n"
        f"// 交易: {len(df)} 笔, 股票: {len(trades_by_code)} 只\n"
        f"// 原因映射: 买入={list(BUY_REASON_MAP.values())}, 卖出={list(SELL_REASON_MAP.values())}\n"
        "var BACKTEST_TRADES = " + json.dumps(trades_by_code, ensure_ascii=False, indent=2) + ";\n"
    )
    with open(OUTPUT_JS, "w", encoding="utf-8") as f:
        f.write(js_content)
    print(f"JS 文件已导出: {OUTPUT_JS} ({os.path.getsize(OUTPUT_JS)} bytes)")

    # 同时导出 JSON（备用）
    with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump(trades_by_code, f, ensure_ascii=False, indent=2)
    print(f"JSON 文件已导出: {OUTPUT_JSON}")

    # 同时更新自选股列表
    _generate_stock_list(trades_by_code)

    # 刷新浏览器缓存版本号
    _bust_browser_cache()


def _bust_browser_cache():
    """用当前时间戳替换 index.html 中 backtest-trades.js 的版本号，强制浏览器重新加载"""
    import re
    from datetime import datetime

    if not os.path.exists(INDEX_HTML):
        return

    ts = datetime.now().strftime("%Y%m%d%H%M%S")
    with open(INDEX_HTML, "r", encoding="utf-8") as f:
        html = f.read()

    new_html, n = re.subn(
        r'backtest-trades\.js\?v=[^"\']*',
        f'backtest-trades.js?v={ts}',
        html,
    )
    if n > 0:
        with open(INDEX_HTML, "w", encoding="utf-8") as f:
            f.write(new_html)
        print(f"浏览器缓存版本号已更新: v={ts}")


def _generate_stock_list(trades_by_code):
    """根据回测数据 + 股票名称字典，生成 strategy-b-stocks.js"""
    import re

    names = {}
    if os.path.exists(STOCK_NAME_DICT_JS):
        with open(STOCK_NAME_DICT_JS, "r", encoding="utf-8") as f:
            for m in re.finditer(r"'[a-z]+(\d+)':\s*'([^']+)'", f.read()):
                names[m.group(1)] = m.group(2)

    stocks = [{"code": c, "name": names.get(c, "")} for c in sorted(trades_by_code.keys())]

    js = (
        "// 自选股列表 (由 export_backtest_for_kline.py 自动生成)\n"
        f"// 股票: {len(stocks)} 只\n"
        "(function() {\n"
        "  var s = " + json.dumps(stocks, ensure_ascii=False) + ";\n"
        '  localStorage.setItem("stockList", JSON.stringify(s));\n'
        '  console.log("自选股已更新: " + s.length + " 只回测股票");\n'
        "})();\n"
    )
    with open(OUTPUT_STOCK_LIST_JS, "w", encoding="utf-8") as f:
        f.write(js)
    print(f"自选股列表已导出: {OUTPUT_STOCK_LIST_JS} ({len(stocks)} 只)")


if __name__ == "__main__":
    main()

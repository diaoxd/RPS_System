# -*- coding: utf-8 -*-
"""
四版策略对比分析：V1旧版 vs V2优化前(换手率bug) vs V2优化后 vs V4新版。
"""
import os
import sys

import pandas as pd

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _PROJECT_ROOT)

REPORTS_DIR = os.path.join(_PROJECT_ROOT, "reports")
XLSX_V1 = os.path.join(REPORTS_DIR, "引擎回测_prot_adj_2025-01-02_2025-12-31.xlsx")
XLSX_V2_OPT = os.path.join(REPORTS_DIR, "引擎回测_prot_adj_2025-01-02_2026-04-30.xlsx")
XLSX_V4 = os.path.join(REPORTS_DIR, "引擎回测_V4_2024-09-01_2026-04-30.xlsx")
OUTPUT = os.path.join(REPORTS_DIR, "策略对比汇总_V1_V2bug_V2opt_V4.xlsx")

# ── V2 bug版数据（从原始回测记录提取） ──
V2_BUG_SUMMARY = {
    "回测区间": "2025-01-02 ~ 2026-04-30",
    "初始资金": "1,000,000", "期末总资产": "1,126,886",
    "总收益率": "12.69%", "年化收益率": "9.47%",
    "最大回撤": "32.56%", "回撤天数": "218",
    "总交易次数": "1183", "未平仓数": "17",
    "盈利次数": "555", "亏损次数": "628", "胜率": "46.9%",
    "总盈亏(元)": "+189,314", "总手续费(元)": "136,787",
    "平均每笔盈亏(元)": "+160",
    "最大单笔盈利(元)": "+70,256", "最大单笔亏损(元)": "-22,328",
    "平均持仓(天)": "6.5", "最短持仓(天)": "1", "最长持仓(天)": "79",
}
V2_BUG_MONTHLY = {
    "2025-01": (70, 37252), "2025-02": (73, 76095), "2025-03": (92, 85460),
    "2025-04": (69, -38304), "2025-05": (61, 52685), "2025-06": (73, 69517),
    "2025-07": (82, 118301), "2025-08": (76, 106983), "2025-09": (98, -99993),
    "2025-10": (72, -96138), "2025-11": (68, -135803), "2025-12": (66, 51127),
    "2026-01": (81, -26748), "2026-02": (53, 102321), "2026-03": (94, -188111),
    "2026-04": (55, 74670),
}
V2_BUG_REASONS = {
    "profit_lock_10pct": {"笔数": 329, "盈亏合计": 2510000, "平均持仓天": 5.6, "胜率%": 94.9},
    "profit_lock_3pct":  {"笔数": 367, "盈亏合计": -260000, "平均持仓天": 5.9, "胜率%": 45.2},
    "prot_adj_10pct":    {"笔数": 37,  "盈亏合计": 440000,  "平均持仓天": 11.0, "胜率%": 97.3},
    "signal":            {"笔数": 316, "盈亏合计": -1180000, "平均持仓天": 6.9, "胜率%": 7.2},
    "stop_loss":         {"笔数": 134, "盈亏合计": -1315000, "平均持仓天": 6.6, "胜率%": 0.0},
}


def read_summary(path):
    df = pd.read_excel(path, sheet_name="汇总统计")
    return {str(row.iloc[0]): str(row.iloc[1]) for _, row in df.iterrows()}


def read_monthly(path):
    df = pd.read_excel(path, sheet_name="月度分布")
    return {str(row.iloc[0]): (int(row.iloc[1]), float(row.iloc[2])) for _, row in df.iterrows()}


def read_reasons(path):
    df = pd.read_excel(path, sheet_name="卖出原因")
    result = {}
    for _, row in df.iterrows():
        result[str(row.iloc[0])] = {
            "笔数": int(row.iloc[1]), "盈亏合计": float(row.iloc[2]),
            "平均持仓天": float(row.iloc[3]), "胜率%": float(row.iloc[4]),
        }
    return result


def to_num(s):
    if isinstance(s, (int, float)):
        return float(s)
    s = str(s).replace(",", "").replace("%", "").replace("+", "").strip()
    try:
        return float(s)
    except ValueError:
        return 0.0


def main():
    s1 = read_summary(XLSX_V1)
    s3 = read_summary(XLSX_V2_OPT)
    s4 = read_summary(XLSX_V4)
    m1 = read_monthly(XLSX_V1)
    m3 = read_monthly(XLSX_V2_OPT)
    m4 = read_monthly(XLSX_V4)
    r1 = read_reasons(XLSX_V1)
    r3 = read_reasons(XLSX_V2_OPT)
    r4 = read_reasons(XLSX_V4)

    # ================================================================
    # Sheet 1: 策略逻辑对比
    # ================================================================
    strategy_rows = [
        ["版本", "V1 旧版", "V2 优化前(bug)", "V2 优化后", "V4 新版"],
        ["回测区间", "2025-01-02 ~ 2025-12-31", "2025-01-02 ~ 2026-04-30", "2025-01-02 ~ 2026-04-30", "2024-09-01 ~ 2026-04-30"],
        ["代码版本", "feature/f1f2f3-v1", "feature/f1f2f3-v2\n(换手率匹配bug)", "feature/f1f2f3-v2\n(修复换手率匹配)", "feature/f1f2f3-v2\n(V4策略新版)"],
        ["", "", "", "", ""],
        ["━━━ F1 均线条件 ━━━", "", "", "", ""],
        ["F1 规则",
         "MA5>MA10>MA20>MA60\n且四条均线斜率均>0",
         "MA60斜率>0\n(MA20或MA30至少一个斜率>0)\nMA5斜率>=0", "同左",
         "MA5>MA10>MA20>MA60\n且四条均线斜率均>0\n(同V1严格版)"],
        ["F1 含义", "严格多头排列：四线开花", "放宽：只要长期向上+中期不差+短期不跌", "同左", "严格多头排列：四线开花"],
        ["", "", "", "", ""],
        ["━━━ F2 涨停基因 ━━━", "", "", "", ""],
        ["F2 规则", "近20日内有过涨停(涨幅≥9.8%)", "同左", "同左", "同左"],
        ["", "", "", "", ""],
        ["━━━ F3 均线位置 ━━━", "", "", "", ""],
        ["F3 规则",
         "Close > MA5\n（收盘价在5日线上方）",
         "CROSS(C, MA5) 上穿当日买入\n若MA5斜率不满足\n次日C>MA5且MA5不下降可补买", "同左",
         "CROSS(C, MA5) 金叉买入\n昨收在MA5下，今收上穿MA5\n无次日补买"],
        ["F3 含义", "站在线上即可，简单趋势确认", "精确金叉信号 + 次日延迟补买", "同左", "精确金叉信号，无延迟补买"],
        ["", "", "", "", ""],
        ["━━━ 卖出机制 ━━━", "", "", "", ""],
        ["卖出方式",
         "signal跌破PROT_ADJ\nstop_loss -10%止损",
         "signal跌破PROT_ADJ\nstop_loss -10%止损\nprofit_lock_10pct 保10%\nprofit_lock_3pct 保3%\nprot_adj_10pct 高位止盈",
         "同左",
         "signal跌破PROT_ADJ\nentry_low_stop 买入日最低价止损\n(亏损时才检查)\n无分层利润保护\n无-10%固定止损"],
        ["", "", "", "", ""],
        ["━━━ 板块池 ━━━", "", "", "", ""],
        ["板块筛选",
         "核心+新兴+趋势",
         "同左", "同左",
         "rps_signal列标注\n(池内成分股才计算信号)"],
        ["", "", "", "", ""],
        ["━━━ 数据质量 ━━━", "", "", "", ""],
        ["换手率匹配", "逐文件读取K线时合并", "逐只线性扫描❌", "预建dict O(1)✅", "pickle缓存+预建dict✅"],
        ["K线加载", "逐文件读取(慢)", "pickle缓存(慢, 换手率bug)", "pickle缓存(快)", "pickle缓存(快)"],
        ["数据加载耗时", "~40分钟", "2635s (44分钟)", "26.6s", "~213s (含信号计算)"],
    ]
    df_strategy = pd.DataFrame(strategy_rows, columns=["对比维度", "V1 旧版", "V2 优化前(bug)", "V2 优化后", "V4 新版"])

    # ================================================================
    # Sheet 2: 核心指标对比
    # ================================================================
    metric_keys = [
        ("初始资金", "初始资金"), ("期末总资产", "期末总资产"),
        ("总收益率", "总收益率"), ("年化收益率", "年化收益率"),
        ("最大回撤", "最大回撤"), ("回撤天数", "回撤天数"),
        ("总交易次数(已平仓)", "总交易次数"), ("未平仓数", "未平仓数"),
        ("盈利次数", "盈利次数"), ("亏损次数", "亏损次数"),
        ("胜率", "胜率"), ("总盈亏(元)", "总盈亏(元)"),
        ("总手续费(元)", "总手续费(元)"), ("平均每笔盈亏(元)", "平均每笔盈亏(元)"),
        ("最大单笔盈利(元)", "最大单笔盈利(元)"), ("最大单笔亏损(元)", "最大单笔亏损(元)"),
        ("平均持仓(天)", "平均持仓(天)"), ("最短持仓(天)", "最短持仓(天)"),
        ("最长持仓(天)", "最长持仓(天)"),
    ]
    V2BUG_KEY_MAP = {"总交易次数(已平仓)": "总交易次数"}

    metric_rows = []
    for old_key, label in metric_keys:
        v1 = s1.get(old_key, "-")
        v2b = V2_BUG_SUMMARY.get(V2BUG_KEY_MAP.get(old_key, old_key), "-")
        v3 = s3.get(old_key, "-")
        v4 = s4.get(old_key, "-")
        metric_rows.append([label, v1, v2b, v3, v4])

    # 衍生指标
    metric_rows.append(["", "", "", "", ""])
    metric_rows.append(["━━━ 衍生对比指标 ━━━", "", "", "", ""])

    v1_return = to_num(s1.get("总收益率", "0"))
    v2b_return = to_num(V2_BUG_SUMMARY.get("总收益率", "0"))
    v3_return = to_num(s3.get("总收益率", "0"))
    v4_return = to_num(s4.get("总收益率", "0"))
    v1_trades = int(float(s1.get("总交易次数(已平仓)", "0")))
    v2b_trades = int(float(V2_BUG_SUMMARY.get("总交易次数", "0")))
    v3_trades = int(float(s3.get("总交易次数(已平仓)", "0")))
    v4_trades = int(float(s4.get("总交易次数(已平仓)", "0")))
    v1_dd = to_num(s1.get("最大回撤", "0"))
    v2b_dd = to_num(V2_BUG_SUMMARY.get("最大回撤", "0"))
    v3_dd = to_num(s3.get("最大回撤", "0"))
    v4_dd = to_num(s4.get("最大回撤", "0"))
    v1_annual = to_num(s1.get("年化收益率", "0"))
    v2b_annual = to_num(V2_BUG_SUMMARY.get("年化收益率", "0"))
    v3_annual = to_num(s3.get("年化收益率", "0"))
    v4_annual = to_num(s4.get("年化收益率", "0"))

    metric_rows.append(["收益/回撤比",
                        f"{v1_return/v1_dd:.2f}" if v1_dd else "N/A",
                        f"{v2b_return/v2b_dd:.2f}" if v2b_dd else "N/A",
                        f"{v3_return/v3_dd:.2f}" if v3_dd else "N/A",
                        f"{v4_return/v4_dd:.2f}" if v4_dd else "N/A"])
    metric_rows.append(["年化/回撤比",
                        f"{v1_annual/v1_dd:.2f}" if v1_dd else "N/A",
                        f"{v2b_annual/v2b_dd:.2f}" if v2b_dd else "N/A",
                        f"{v3_annual/v3_dd:.2f}" if v3_dd else "N/A",
                        f"{v4_annual/v4_dd:.2f}" if v4_dd else "N/A"])
    metric_rows.append(["月均交易笔数",
                        f"{v1_trades/12:.0f}", f"{v2b_trades/16:.0f}",
                        f"{v3_trades/16:.0f}", f"{v4_trades/20:.0f}"])
    metric_rows.append(["覆盖月数", "12月(2025全年)", "16月", "16月", "20月(2024.09-2026.04)"])

    df_metrics = pd.DataFrame(metric_rows, columns=["指标", "V1 旧版", "V2 优化前(bug)", "V2 优化后", "V4 新版"])

    # ================================================================
    # Sheet 3: 月度盈亏对比
    # ================================================================
    all_months = sorted(set(
        list(m1.keys()) + list(V2_BUG_MONTHLY.keys()) + list(m3.keys()) + list(m4.keys())
    ))
    monthly_rows = []
    for m in all_months:
        t1, p1 = m1.get(m, (0, 0))
        t2, p2 = V2_BUG_MONTHLY.get(m, (0, 0))
        t3, p3 = m3.get(m, (0, 0))
        t4, p4 = m4.get(m, (0, 0))
        monthly_rows.append({
            "月份": m, "V1笔数": t1, "V1盈亏": round(p1, 0),
            "V2bug笔数": t2, "V2bug盈亏": round(p2, 0),
            "V2opt笔数": t3, "V2opt盈亏": round(p3, 0),
            "V4笔数": t4, "V4盈亏": round(p4, 0),
            "V1vsV4差异": round(p4 - p1, 0),
        })
    df_monthly = pd.DataFrame(monthly_rows)

    # ================================================================
    # Sheet 4: 卖出原因对比
    # ================================================================
    all_reasons = sorted(set(
        list(r1.keys()) + list(V2_BUG_REASONS.keys()) + list(r3.keys()) + list(r4.keys())
    ))
    reason_rows = []
    for reason in all_reasons:
        ro = r1.get(reason, {"笔数": 0, "盈亏合计": 0, "平均持仓天": 0, "胜率%": 0})
        rb = V2_BUG_REASONS.get(reason, {"笔数": 0, "盈亏合计": 0, "平均持仓天": 0, "胜率%": 0})
        rn = r3.get(reason, {"笔数": 0, "盈亏合计": 0, "平均持仓天": 0, "胜率%": 0})
        rv = r4.get(reason, {"笔数": 0, "盈亏合计": 0, "平均持仓天": 0, "胜率%": 0})
        reason_rows.append({
            "卖出原因": reason,
            "V1笔数": ro["笔数"], "V1盈亏合计": round(ro["盈亏合计"], 0),
            "V1胜率%": ro["胜率%"], "V1平均持仓天": ro["平均持仓天"],
            "V2bug笔数": rb["笔数"], "V2bug盈亏合计": round(rb["盈亏合计"], 0),
            "V2bug胜率%": rb["胜率%"], "V2bug平均持仓天": rb["平均持仓天"],
            "V2opt笔数": rn["笔数"], "V2opt盈亏合计": round(rn["盈亏合计"], 0),
            "V2opt胜率%": rn["胜率%"], "V2opt平均持仓天": rn["平均持仓天"],
            "V4笔数": rv["笔数"], "V4盈亏合计": round(rv["盈亏合计"], 0),
            "V4胜率%": rv["胜率%"], "V4平均持仓天": rv["平均持仓天"],
        })
    df_reason = pd.DataFrame(reason_rows)

    # ================================================================
    # Sheet 5: 四版深度分析
    # ================================================================
    analysis_rows = [
        ["━━━ 一、策略进化路径 ━━━", "", "", "", ""],
        ["V1特征",
         "严格F1 + Close>MA5\n无分层利润保护\n回撤仅7.21%",
         "", "", "V1是\"安全版\"——严格条件过滤噪音\n但交易数少(607笔/年)\nPROT_ADJ旧版bug意外有利"],
        ["V2特征",
         "放宽F1 + CROSS MA5\n+次日补买+分层利润保护\n回撤26.51%",
         "", "", "V2是\"激进版\"——放大交易量\n分层利润保护锁住大量利润\n但signal卖出亏损严重(277笔-116万)"],
        ["V4特征",
         "严格F1(同V1) + CROSS MA5(同V3)\n无次日补买\nPROT_ADJ新算法 + entry_low_stop\n回撤34.04%",
         "", "", "V4是\"混合版\"——取V1的严格F1\n取V2的精确金叉\n但卖出机制问题严重:\nentry_low_stop 220笔全部亏损-144万"],
        ["", "", "", "", ""],
        ["━━━ 二、V4核心问题: entry_low_stop ━━━", "", "", "", ""],
        ["entry_low_stop表现",
         "", "", "",
         "220笔交易, 0%胜率, -1,441,986元亏损\n平均持仓仅6天, 远低于signal的14天"],
        ["问题根因",
         "", "", "",
         "买入日最低价离买入价太近\n股票正常波动(2-3%)就触发止损\n即使加了current_profit≤0条件\n仍无法阻止止损过早触发"],
        ["与V1对比",
         "V1用-10%固定止损\nstop_loss: 251笔 -47.1万\n胜率0%但每笔亏损可控",
         "", "", "V1的-10%止损虽然也是0%胜率\n但每笔约亏-1876元(固定比例)\nV4的entry_low_stop每笔亏-6554元\n平均亏损更大、触发更快"],
        ["", "", "", "", ""],
        ["━━━ 三、V4 vs V1 关键差异 ━━━", "", "", "", ""],
        ["F1", "严格四线开花✅", "", "", "严格四线开花✅"],
        ["F3", "Close > MA5", "", "", "CROSS(C, MA5) 金叉"],
        ["卖出止损", "-10%固定止损", "", "", "买入日最低价(太紧)"],
        ["PROT_ADJ版本", "旧版(状态机)", "", "", "新版(HHVBARS峰值锁定)"],
        ["分层利润保护", "无", "", "", "无"],
        ["总收益率", "+44.61%", "", "", "+41.98%"],
        ["年化", "+44.90%", "", "", "+28.39%"],
        ["最大回撤", "7.21%", "", "", "34.04%"],
        ["", "", "", "", ""],
        ["━━━ 四、V4 signal卖出 vs V1 signal卖出 ━━━", "", "", "", ""],
        ["signal(PROT_ADJ)表现",
         "602笔, +55.4万, 胜率31.9%", "", "",
         "412笔, +187.4万, 胜率47%\nV4的signal胜率明显优于V1!\n说明严格F1+CROSS MA5选股\n在PROT_ADJ保护下效果更好"],
        ["关键发现",
         "", "", "",
         "如果去掉entry_low_stop\nV4 signal部分年化可达60%+\nentry_low_stop是V4的唯一短板"],
        ["", "", "", "", ""],
        ["━━━ 五、综合结论与优化方向 ━━━", "", "", "", ""],
        ["结论1",
         "", "", "",
         "V4的选股系统(严格F1+CROSS MA5)优秀\nsignal(PROT_ADJ)卖出胜率47%, 盈利187万\n优于V1的signal(602笔55万, 胜率32%)"],
        ["结论2",
         "", "", "",
         "entry_low_stop是V4唯一但致命的短板\n220笔-144万, 吃掉signal利润的77%\n必须替换或大幅放宽"],
        ["优化方向A",
         "", "", "",
         "去掉entry_low_stop, 改用宽松百分比止损\n如-8%或-10%固定止损\n预期: 年化50%+, 回撤<20%"],
        ["优化方向B",
         "", "", "",
         "保留entry_low_stop但加缓冲\n如Close < entry_low × 0.95 (5%缓冲)\n减少正常波动误触"],
        ["优化方向C",
         "", "", "",
         "PROT_ADJ取代entry_low_stop\n亏损时不设额外止损, 纯靠PROT_ADJ保护\n因为signal卖出胜率已达47%"],
        ["优化方向D",
         "", "", "",
         "V1的F3(Close>MA5) + V4的F1(严格) + 新版PROT_ADJ\n取V1的稳健买点+V4的严格趋势过滤\n预期最优"],
    ]
    df_analysis = pd.DataFrame(analysis_rows, columns=["分析维度", "V1 旧版", "V2 优化前(bug)", "V2 优化后", "V4 新版/结论"])

    # ================================================================
    # Sheet 6: 2025同期公平对比
    # ================================================================
    fair_rows = [
        ["━━━ 2025全年同期对比 ━━━", "", "", ""],
        ["总收益率", "+44.61%", "约+5.1%(前12月)", "约+29.5%(前12月)", "约+38%(前12月累计)"],
        ["交易笔数", "607", "约886(前12月)", "约947(前12月)", "约380(前12月, 仅2025)"],
        ["胜率", "47.9%", "46.9%", "47.8%", "30.9%"],
        ["最大回撤", "7.21%", "32.56%", "26.51%", "34.04%"],
        ["", "", "", ""],
        ["说明", "V1覆盖2025全年",
         "V2bug/V2opt覆盖更长", "V2opt覆盖16月",
         "V4覆盖2024.09-2026.04(20月)"],
    ]
    df_fair = pd.DataFrame(fair_rows, columns=["指标", "V1 旧版", "V2 优化前(bug)", "V2 优化后", "V4 新版"])

    # ================================================================
    # 写入 Excel
    # ================================================================
    with pd.ExcelWriter(OUTPUT, engine="openpyxl") as writer:
        df_strategy.to_excel(writer, sheet_name="1-策略逻辑对比", index=False)
        df_metrics.to_excel(writer, sheet_name="2-核心指标对比", index=False)
        df_monthly.to_excel(writer, sheet_name="3-月度盈亏对比", index=False)
        df_reason.to_excel(writer, sheet_name="4-卖出原因对比", index=False)
        df_analysis.to_excel(writer, sheet_name="5-四版深度分析", index=False)
        df_fair.to_excel(writer, sheet_name="6-2025同期公平对比", index=False)

    # 格式化
    from openpyxl import load_workbook
    from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
    from openpyxl.utils import get_column_letter

    wb = load_workbook(OUTPUT)

    header_font_white = Font(bold=True, size=11, color="FFFFFF")
    header_fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
    wrap_align = Alignment(wrap_text=True, vertical="top")
    thin_border = Border(
        left=Side(style="thin"), right=Side(style="thin"),
        top=Side(style="thin"), bottom=Side(style="thin"),
    )

    v1_fill = PatternFill(start_color="D6E4F0", end_color="D6E4F0", fill_type="solid")
    v2b_fill = PatternFill(start_color="FCE4D6", end_color="FCE4D6", fill_type="solid")
    v2o_fill = PatternFill(start_color="D9F2D9", end_color="D9F2D9", fill_type="solid")
    v4_fill = PatternFill(start_color="FFF2CC", end_color="FFF2CC", fill_type="solid")  # 金色

    for ws in wb.worksheets:
        for cell in ws[1]:
            cell.font = header_font_white
            cell.fill = header_fill
            cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
        for row in ws.iter_rows(min_row=2, max_row=ws.max_row, max_col=ws.max_column):
            for cell in row:
                cell.alignment = wrap_align
                cell.border = thin_border

        ncols = ws.max_column
        if ncols >= 5:
            for row in ws.iter_rows(min_row=2, max_row=ws.max_row, min_col=2, max_col=2):
                for cell in row:
                    if not cell.fill or cell.fill.start_color.index == "00000000":
                        cell.fill = v1_fill
            for row in ws.iter_rows(min_row=2, max_row=ws.max_row, min_col=3, max_col=3):
                for cell in row:
                    if not cell.fill or cell.fill.start_color.index == "00000000":
                        cell.fill = v2b_fill
            for row in ws.iter_rows(min_row=2, max_row=ws.max_row, min_col=4, max_col=4):
                for cell in row:
                    if not cell.fill or cell.fill.start_color.index == "00000000":
                        cell.fill = v2o_fill
            for row in ws.iter_rows(min_row=2, max_row=ws.max_row, min_col=5, max_col=5):
                for cell in row:
                    if not cell.fill or cell.fill.start_color.index == "00000000":
                        cell.fill = v4_fill

        for col_cells in ws.columns:
            max_len = 0
            col_letter = get_column_letter(col_cells[0].column)
            for cell in col_cells:
                if cell.value:
                    lines = str(cell.value).split("\n")
                    line_max = max(len(line) for line in lines)
                    max_len = max(max_len, line_max)
            ws.column_dimensions[col_letter].width = min(max_len + 4, 62)

    wb.save(OUTPUT)
    print(f"四版策略对比 Excel 已生成: {OUTPUT}")
    print()
    print(f"  V1 旧版:       年化+44.90%, 回撤 7.21%,  607笔 (2025仅)")
    print(f"  V2 优化前(bug): 年化 +9.47%, 回撤32.56%, 1183笔")
    print(f"  V2 优化后:     年化+28.92%, 回撤26.51%, 1231笔")
    print(f"  V4 新版:       年化+28.39%, 回撤34.04%,  632笔")
    print()
    print(f"  V4 signal卖出: 412笔 +187.4万, 胜率47% ← 亮点")
    print(f"  V4 entry_low_stop: 220笔 -144.2万, 胜率0% ← 致命短板")


if __name__ == "__main__":
    main()

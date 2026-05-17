# -*- coding: utf-8 -*-
"""
【仅用于 QMT 策略编辑器内粘贴，不要在普通 Python 里直接运行】

集成思路（ContextInfo 只在 QMT 进程里存在，Flask/Web 无法调用）：

1. 在 QMT 新建 Python 策略，在 init 或 handlebar 里调用 ``ContextInfo.get_trading_dates``，
   参数格式以你安装的「迅投 QMT / 券商」Python API 文档为准（市场代码、起止时间、count 等）。
2. 将返回的日期统一格式化为 ``YYYY-MM-DD``，逗号拼接成一行。
3. 任选一种方式交给本仓库 ``trading_calendar_service`` 读取：
   - 写入项目下 ``cache/qmt_trading_dates.txt``（UTF-8，单行逗号分隔）；
   - 或启动 Web 前设置环境变量 ``RPS_QMT_TRADING_DATES`` 为同一字符串；
   - 或自定义路径并设置 ``RPS_QMT_TRADING_DATES_FILE``。

下面为**示意代码**，请按官方文档把 ``get_trading_dates`` 的实参改成你环境可用的形式。
"""


def _demo_format_dates(dates_from_api) -> str:
    """将 QMT 返回的日期列表/元组转为 2026-04-18,2026-04-17,..."""
    out = []
    for x in dates_from_api or []:
        s = str(x).strip()
        if len(s) >= 8 and s[:8].isdigit():
            out.append(f"{s[:4]}-{s[4:6]}-{s[6:8]}")
        elif len(s) >= 10 and s[4] == "-" and s[7] == "-":
            out.append(s[:10])
    return ",".join(out)


# ---- 以下函数名与签名需与 QMT 策略模板一致（示例） ----
#
# def init(ContextInfo):
#     pass
#
#
# def handlebar(ContextInfo):
#     # 示例：拉取一段日历（参数请查文档，勿照搬）
#     # raw = ContextInfo.get_trading_dates("SH", "20250101", "20261231", -1)
#     raw = []
#     line = _demo_format_dates(raw)
#     out_path = r"c:\tool\RPS市场分析系统\cache\qmt_trading_dates.txt"
#     try:
#         os.makedirs(os.path.dirname(out_path), exist_ok=True)
#         with open(out_path, "w", encoding="utf-8") as f:
#             f.write(line)
#     except Exception as e:
#         print("写入失败", e)

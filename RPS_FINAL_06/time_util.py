# -*- coding: utf-8 -*-
"""
交易日与「应补区间」等时间工具占位类。

后期可在此集中实现：精确交易所日历、数据库最近交易日与今日应补交易日数量、
与 QMT ContextInfo / 本地文件的对接等；业务代码仅依赖 ``TimeUtil`` 的稳定接口。
"""


from __future__ import annotations


class TimeUtil:
    """
    预留入口：当前不实现严谨逻辑，避免与现有 ``trading_calendar_service`` 重复。

    后期建议方法示例（未实现）：
    - ``expected_latest_trade_date() -> date``
    - ``missing_trade_dates_since(db_latest: date, calendar_end: date) -> list[date]``
    """

    @staticmethod
    def placeholder() -> None:
        """仅占位，便于静态检查引用本类。"""
        return None


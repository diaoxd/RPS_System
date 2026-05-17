#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
覆盖 ``trading_calendar_service.resolve_sector_constituents_trade_date``：

1. 显式传入交易日：必须与入参一致（成分股补数 / 指定日入库）。
2. 未传入时：应等于 ``get_expected_latest_trade_date`` 的返回值（本地星期对齐或测试 mock），
   此处用 mock 固定为某日，避免单测依赖网络和 token。

运行：
  python -m unittest RPS_FINAL_06.tests.test_trading_calendar_sector_date -v

说明：unittest 默认「全绿」时只打印一行汇总，不会逐条 echo；需要过程输出请加 ``-v``。
"""

import unittest
from datetime import date
from unittest.mock import patch

from trading_calendar_service import resolve_sector_constituents_trade_date


class TestResolveSectorConstituentsTradeDate(unittest.TestCase):
    def test_explicit_returns_same_day(self) -> None:
        d = date(2025, 4, 17)
        out, note = resolve_sector_constituents_trade_date(d)
        self.assertEqual(out, d)
        self.assertIn("指定", note)

    @patch("trading_calendar_service.get_expected_latest_trade_date")
    def test_implicit_uses_expected_trade_date(self, mock_exp) -> None:
        """未指定日时走期望最近交易日（例如周日跑任务应对齐周五，由日历函数决定）。"""
        mock_exp.return_value = (date(2025, 4, 18), "fallback", None)
        out, note = resolve_sector_constituents_trade_date(None)
        self.assertEqual(out, date(2025, 4, 18))
        self.assertIn("期望", note)
        mock_exp.assert_called_once()


if __name__ == "__main__":
    unittest.main()

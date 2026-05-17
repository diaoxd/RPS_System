# -*- coding: utf-8 -*-
"""trading_calendar_service：无 Token 时走 fallback。"""

import os
import unittest
from datetime import date
from unittest.mock import patch

from trading_calendar_service import _fallback_expected_trade_date, get_expected_latest_trade_date


class TestTradingCalendarService(unittest.TestCase):
    def test_fallback_monday(self) -> None:
        mon = date(2026, 4, 20)
        self.assertEqual(_fallback_expected_trade_date(mon), date(2026, 4, 17))

    @patch.dict(os.environ, {}, clear=True)
    @patch("trading_calendar_service.load_project_config")
    @patch("trading_calendar_service.get_cfg")
    def test_no_token_uses_fallback(self, mock_get_cfg, mock_load_cfg) -> None:
        from trading_calendar_service import invalidate_trade_cal_cache

        invalidate_trade_cal_cache()
        mock_load_cfg.return_value = {}
        mock_get_cfg.return_value = ""
        exp, src, note = get_expected_latest_trade_date()
        self.assertEqual(src, "fallback")
        self.assertIsNotNone(note)
        self.assertIsInstance(exp, date)


if __name__ == "__main__":
    unittest.main()

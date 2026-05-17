#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import unittest

from RPS_FINAL_06.multi_period_rps_report_page import MultiPeriodRpsReportPage


class TestMultiPeriodRpsReportPage(unittest.TestCase):
    def test_inject_chart_file(self) -> None:
        raw = {"🔥核心": [{"name": "测试", "type": "概念", "avgData": {}}]}
        out = MultiPeriodRpsReportPage._inject_chart_file(raw)
        self.assertIn("chartFile", out["🔥核心"][0])
        self.assertTrue(out["🔥核心"][0]["chartFile"].endswith(".html"))


if __name__ == "__main__":
    unittest.main()

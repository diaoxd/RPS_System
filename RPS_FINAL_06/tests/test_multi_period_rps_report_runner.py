#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import unittest
from unittest.mock import patch

from RPS_FINAL_06.multi_period_rps_report_runner import MultiPeriodRpsReportRunner


class TestMultiPeriodRpsReportRunner(unittest.TestCase):
    @patch("RPS_FINAL_06.config.load_project_config", return_value={})
    def test_init_builds_components(self, _mock) -> None:
        r = MultiPeriodRpsReportRunner()
        self.assertIsNotNone(r.biz)
        self.assertIsNotNone(r.chart)
        self.assertIsNotNone(r.view)


if __name__ == "__main__":
    unittest.main()

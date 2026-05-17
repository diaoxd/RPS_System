#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import unittest
from unittest.mock import patch

from RPS_FINAL_06.board_rps_chart_exporter import BoardRpsChartExporter
from RPS_FINAL_06.config import RpsFinal06Config


class TestBoardRpsChartExporter(unittest.TestCase):
    def test_build_chart_filename_sanitizes(self) -> None:
        with patch("RPS_FINAL_06.config.load_project_config", return_value={}):
            cfg = RpsFinal06Config()
        ex = BoardRpsChartExporter(cfg)
        fn = ex.build_chart_filename('a/b?name', "概念")
        self.assertTrue(fn.endswith("_概念.html"))
        self.assertNotIn("/", fn)
        self.assertNotIn("?", fn)


if __name__ == "__main__":
    unittest.main()

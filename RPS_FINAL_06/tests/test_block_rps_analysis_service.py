#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import unittest
from unittest.mock import patch

import pandas as pd

from RPS_FINAL_06.block_rps_analysis_service import BoardRpsAnalysisService, normalize_board_code_for_db
from RPS_FINAL_06.config import RpsFinal06Config


class TestBoardRpsAnalysisService(unittest.TestCase):
    def _svc(self) -> BoardRpsAnalysisService:
        with patch("RPS_FINAL_06.config.load_project_config", return_value={}):
            cfg = RpsFinal06Config()
        return BoardRpsAnalysisService(cfg)

    def test_normalize_code_extracts_six_digits(self) -> None:
        svc = self._svc()
        self.assertEqual(svc.normalize_code("SZ000001"), "000001")
        self.assertEqual(svc.normalize_code("880001"), "880001")

    def test_normalize_board_code_for_db_strips_exchange_suffix(self) -> None:
        self.assertEqual(normalize_board_code_for_db("880501.SH"), "880501")
        self.assertEqual(normalize_board_code_for_db("881001.SZ"), "881001")

    def test_identify_pools_empty_rows(self) -> None:
        svc = self._svc()
        df = pd.DataFrame(
            columns=["RPS120", "RPS60", "RPS20", "RPS5", "名称"],
        )
        df["RPS120"] = pd.Series(dtype=float)
        df["RPS60"] = pd.Series(dtype=float)
        df["RPS20"] = pd.Series(dtype=float)
        df["RPS5"] = pd.Series(dtype=float)
        df["名称"] = pd.Series(dtype=str)
        self.assertEqual(svc.identify_pools(df), {})


if __name__ == "__main__":
    unittest.main()

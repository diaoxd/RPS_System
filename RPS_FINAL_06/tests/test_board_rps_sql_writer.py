#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import unittest
from unittest.mock import patch

from RPS_FINAL_06.board_rps_sql_writer import BoardRpsSqlWriter
from RPS_FINAL_06.config import RpsFinal06Config


class TestBoardRpsSqlWriter(unittest.TestCase):
    def test_detect_odbc_driver_returns_str(self) -> None:
        d = BoardRpsSqlWriter.detect_odbc_driver()
        self.assertIsInstance(d, str)
        self.assertTrue(len(d) > 0)

    def test_init_sets_table_name(self) -> None:
        with patch("RPS_FINAL_06.config.load_project_config", return_value={}):
            cfg = RpsFinal06Config()
        w = BoardRpsSqlWriter(cfg)
        self.assertEqual(w.table_name, cfg.sqlserver_table)


if __name__ == "__main__":
    unittest.main()

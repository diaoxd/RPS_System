#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import unittest
from unittest.mock import patch

from RPS_FINAL_06.config import RpsFinal06Config
from RPS_FINAL_06.stock_rps_sql_writer import StockRpsSqlWriter, stock_rps_executemany_batch_size


class TestStockRpsSqlWriter(unittest.TestCase):
    def test_init(self) -> None:
        with patch("RPS_FINAL_06.config.load_project_config", return_value={}):
            cfg = RpsFinal06Config()
        w = StockRpsSqlWriter(cfg)
        self.assertEqual(w.table_name, cfg.sqlserver_stock_table)

    def test_executemany_batch_size_default(self) -> None:
        with patch.dict(os.environ, {"RPS_STOCK_INSERT_BATCH_SIZE": ""}, clear=False):
            self.assertEqual(stock_rps_executemany_batch_size(), 40000)

    def test_executemany_batch_size_from_env(self) -> None:
        with patch.dict("os.environ", {"RPS_STOCK_INSERT_BATCH_SIZE": "8000"}):
            self.assertEqual(stock_rps_executemany_batch_size(), 8000)


if __name__ == "__main__":
    unittest.main()

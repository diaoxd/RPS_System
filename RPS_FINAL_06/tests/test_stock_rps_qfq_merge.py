#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
合并逻辑的最小单元测试（纯内存 DataFrame）。

真实数据耗时与抽样打印请运行::

    python -m RPS_FINAL_06.benchmark_stock_rps_qfq_merge

可选: STOCK_RPS_BENCHMARK_SEED=42 STOCK_RPS_BENCHMARK_ROWS=10
"""

import unittest

import numpy as np
import pandas as pd

from RPS_FINAL_06.stock_rps_qfq_merge import (
    assemble_stock_daily_db_output,
    attach_merge_keys_on_stock_rps_merged,
    merge_stock_rps_with_qfq_ohlcv,
)


def _norm(c):
    s = str(c).strip()
    return s[-6:] if len(s) >= 6 and s[-6:].isdigit() else s.zfill(6)[:6]


class TestStockRpsQfqMerge(unittest.TestCase):
    def test_merge_left_brings_ohlcv(self) -> None:
        stock = pd.DataFrame(
            {
                "code": ["600000.SH", "600000.SH"],
                "date": [20240102, 20240103],
                "RPS5": [10.0, 11.0],
                "RPS20": [20.0, 21.0],
                "turnover_rate": [1.25, 2.5],
            }
        )
        left = attach_merge_keys_on_stock_rps_merged(stock, _norm, max_days=500)
        qfq = pd.DataFrame(
            {
                "code6": ["600000", "600000"],
                "date": [20240102, 20240103],
                "qfq_open": [1.0, 2.0],
                "qfq_high": [1.1, 2.1],
                "qfq_low": [0.9, 1.9],
                "qfq_close": [1.05, 2.05],
                "volume": [1000.0, 2000.0],
                "amount": [1e6, 2e6],
                "pct_chg": [0.5, 1.0],
                "stock_name_qfq": ["浦发银行", "浦发银行"],
            }
        )
        m = merge_stock_rps_with_qfq_ohlcv(left, qfq)
        self.assertEqual(len(m), 2)
        self.assertTrue(np.isclose(m["qfq_close"].iloc[0], 1.05))
        self.assertTrue(np.isclose(m["volume"].iloc[1], 2000.0))
        self.assertEqual(m["stock_name_qfq"].iloc[0], "浦发银行")
        self.assertTrue(np.isclose(m["turnover_rate"].iloc[0], 1.25))

    def test_merge_empty_qfq_preserves_rps(self) -> None:
        stock = pd.DataFrame({"code": ["600000.SH"], "date": [20240102], "RPS5": [10.0]})
        left = attach_merge_keys_on_stock_rps_merged(stock, _norm, max_days=500)
        m = merge_stock_rps_with_qfq_ohlcv(left, pd.DataFrame())
        self.assertEqual(len(m), 1)
        self.assertTrue(pd.isna(m["qfq_close"].iloc[0]))

    def test_assemble_db_output_has_qfq_columns(self) -> None:
        work = pd.DataFrame(
            {
                "_c": ["600000"],
                "date_int": [20240102],
                "RPS5": [10.0],
                "turnover_rate": [1.0],
                "stock_name_qfq": ["浦发银行"],
                "pct_chg": [1.23],
                "qfq_open": [1.0],
                "qfq_high": [1.1],
                "qfq_low": [0.9],
                "qfq_close": [1.05],
                "volume": [100.0],
                "amount": [1000.0],
            }
        )
        out = assemble_stock_daily_db_output(
            work,
            ["RPS5"],
            mapping_name_map={"600000": "浦发"},
            name_map={"600000": "浦发"},
        )
        self.assertEqual(len(out), 1)
        self.assertIn("qfq_close", out.columns)
        self.assertIn("volume", out.columns)
        self.assertIn("turnover_rate", out.columns)


if __name__ == "__main__":
    unittest.main()

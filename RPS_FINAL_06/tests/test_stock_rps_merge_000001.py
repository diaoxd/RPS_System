#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
平安银行 000001：个股 RPS 宽表 → ``attach_merge_keys_on_stock_rps_merged`` 行为验证。

- **正常情况**：各列模拟「多文件 outer 合并后」同一原始 ``code``、同一天、五周期均有值 → 应仅一行，且 RPS 列齐全。
- **合成重复键**：人为造两行、``normalize_board_code_for_db`` 后同为 000001 同一天，但一行缺多数 RPS → 应保留「非空 RPS 更多」的那行。
  用于锁定去重逻辑；**不表示**通达信同批导出一定会产生两种 code 写法。

调试::

    # 打印：默认开；关掉设 RPS_TEST_000001_VERBOSE=0
    python -m unittest RPS_FINAL_06.tests.test_stock_rps_merge_000001 -v

    # 进入 pdb：在测试里已调用 _maybe_break()，需设
    set RPS_TEST_BREAKPOINT=1
    python -m unittest RPS_FINAL_06.tests.test_stock_rps_merge_000001 -v

    # 或在 IDE 里对 ``_maybe_break()`` 或 ``attach_merge_keys...`` 上一行设断点直接跑本文件
"""

from __future__ import annotations

import os
import unittest

import pandas as pd

from RPS_FINAL_06.block_rps_analysis_service import normalize_board_code_for_db
from RPS_FINAL_06.stock_rps_qfq_merge import attach_merge_keys_on_stock_rps_merged

# 调试输出：默认开启；关闭可设环境变量 RPS_TEST_000001_VERBOSE=0
_VERBOSE = os.environ.get("RPS_TEST_000001_VERBOSE", "1").strip().lower() not in (
    "0",
    "false",
    "no",
    "off",
)


def _p(msg: str) -> None:
    if _VERBOSE:
        print(f"[000001-merge-test] {msg}")


def _maybe_break() -> None:
    """需要进入 pdb 时：RPS_TEST_BREAKPOINT=1 python -m unittest ..."""
    if os.environ.get("RPS_TEST_BREAKPOINT", "").strip() in ("1", "true", "yes", "on"):
        breakpoint()


class TestStockRpsMerge000001(unittest.TestCase):
    def test_000001_consistent_code_one_row_per_date_all_rps_preserved(self) -> None:
        """
        模拟 ``load_all_stock_rps_merged`` 输出：code 恒为 ``000001``，某日五周期 + 换手均有值。
        归一化后不得出现重复 (_c, date_int)，RPS 不应被压成「只剩某一列」。
        """
        d = 20240325
        merged = pd.DataFrame(
            {
                "code": ["000001"],
                "date": [d],
                "RPS120": [55.5],
                "RPS60": [54.4],
                "RPS20": [53.3],
                "RPS10": [52.2],
                "RPS5": [51.1],
                "turnover_rate": [1.1681],
            }
        )
        _p("--- test_000001_consistent_code_one_row_per_date_all_rps_preserved ---")
        _p("输入 merged (模拟 load_all_stock_rps_merged 宽表):\n" + merged.to_string())
        _maybe_break()  # 调试：可在此行设 IDE 断点，或设 RPS_TEST_BREAKPOINT=1
        out = attach_merge_keys_on_stock_rps_merged(
            merged, normalize_board_code_for_db, max_days=500
        )
        _p("attach_merge_keys 之后 out:\n" + out.to_string())
        _p(f"行数={len(out)}  _c唯一={out['_c'].unique().tolist() if not out.empty else []}")
        self.assertEqual(len(out), 1, "同一 code、同一日应仅一行")
        self.assertEqual(out["_c"].iloc[0], "000001")
        self.assertEqual(int(out["date_int"].iloc[0]), d)
        for col in ("RPS5", "RPS10", "RPS20", "RPS60", "RPS120"):
            self.assertFalse(pd.isna(out[col].iloc[0]), f"{col} 不应为 NaN")
        self.assertFalse(pd.isna(out["turnover_rate"].iloc[0]))

    def test_000001_two_calendar_days_two_rows(self) -> None:
        merged = pd.DataFrame(
            {
                "code": ["000001", "000001"],
                "date": [20240325, 20240326],
                "RPS5": [1.0, 2.0],
                "RPS10": [3.0, 4.0],
                "RPS20": [5.0, 6.0],
                "RPS60": [7.0, 8.0],
                "RPS120": [9.0, 10.0],
            }
        )
        _p("--- test_000001_two_calendar_days_two_rows ---")
        _p("输入 merged:\n" + merged.to_string())
        out = attach_merge_keys_on_stock_rps_merged(
            merged, normalize_board_code_for_db, max_days=500
        )
        _p(f"输出 out 行数={len(out)}\n" + out.to_string())
        self.assertEqual(len(out), 2)

    def test_synthetic_two_raw_codes_same_000001_same_day_dedupe_keeps_richer_row(self) -> None:
        """
        合成：两行不同 ``code`` 字符串，经 ``normalize_board_code_for_db`` 均为 000001、同一天；
        一行仅 RPS10 有值，另一行五周期齐全。期望保留五周期齐全的那行。

        说明：用于回归测试「重复 (_c,date_int) 时按 RPS 完整度选行」；与是否同批导出无关。
        """
        d = 20240325
        merged = pd.DataFrame(
            {
                "code": ["000001", "1A0001"],
                "date": [d, d],
                "RPS120": [float("nan"), 55.0],
                "RPS60": [float("nan"), 54.0],
                "RPS20": [float("nan"), 53.0],
                "RPS10": [43.8, 52.0],
                "RPS5": [float("nan"), 51.0],
            }
        )
        _p("--- test_synthetic_two_raw_codes_same_000001_same_day_dedupe_keeps_richer_row ---")
        _p(
            f"归一化预览: 000001 -> {normalize_board_code_for_db('000001')!r}  "
            f"1A0001 -> {normalize_board_code_for_db('1A0001')!r}"
        )
        _p("输入 merged（两行同日复键）:\n" + merged.to_string())
        _maybe_break()
        out = attach_merge_keys_on_stock_rps_merged(
            merged, normalize_board_code_for_db, max_days=500
        )
        _p("去重后 out (应 1 行、保留五周期齐全):\n" + out.to_string())
        self.assertEqual(len(out), 1)
        self.assertFalse(pd.isna(out["RPS5"].iloc[0]))
        self.assertFalse(pd.isna(out["RPS120"].iloc[0]))
        self.assertAlmostEqual(float(out["RPS10"].iloc[0]), 52.0, places=3)


@unittest.skipUnless(
    os.environ.get("RPS_TEST_EXTDATA_READ_000001", "").strip().lower() in ("1", "true", "yes"),
    "设置 RPS_TEST_EXTDATA_READ_000001=1 且配置好 tdx_extdata_dir 后可选跑真机读盘（较慢）",
)
class TestStockRpsMerge000001ExtdataOptional(unittest.TestCase):
    """
    可选：从本机 ``Tdx_ext_data_reader.load_all_stock_rps_merged`` 抽样 000001。
    需 project_config 中 extdata 路径可读。
    """

    def test_read_merged_filter_000001_sample(self) -> None:
        import importlib.util

        root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
        path = os.path.join(root, "Tdx_ext_data_reader.py")
        spec = importlib.util.spec_from_file_location("tdx_ext_reader_test", path)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        merged = mod.load_all_stock_rps_merged(base_dir=None, scale_0_100=True)
        _p("--- test_read_merged_filter_000001_sample (真机 extdata) ---")
        _p(f"load_all_stock_rps_merged 总行数={0 if merged is None else len(merged)}")
        if merged is None or merged.empty:
            self.skipTest("extdata 合并结果为空")
        sub = merged[merged["code"].astype(str).str.contains("000001", regex=False)]
        _p(f"含 000001 子集行数={len(sub)}  code样例(前10个唯一值)={sub['code'].astype(str).unique()[:10].tolist()}")
        if sub.empty:
            self.skipTest("extdata 中未找到含 000001 的 code 行（不同环境写法可能不同）")
        _maybe_break()
        out = attach_merge_keys_on_stock_rps_merged(
            sub.head(500), normalize_board_code_for_db, max_days=500
        )
        _p(
            f"attach_merge_keys 后行数={len(out)}  存在重复(_c,date_int)?={out.duplicated(subset=['_c', 'date_int']).any()}"
        )
        self.assertFalse(out.empty)
        dups = out.duplicated(subset=["_c", "date_int"], keep=False)
        self.assertFalse(dups.any(), "归一化后不应再存在重复 (_c, date_int)")


if __name__ == "__main__":
    unittest.main()

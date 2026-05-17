#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
运行示例（项目根目录）::

    python -m unittest RPS_FINAL_06.tests.test_tdx_export_date_parser -v

不要用 ``-b``，否则通过用例时 unittest 可能丢弃输出；日志用 stderr，便于在控制台看到。
"""

import sys
import unittest

from RPS_FINAL_06.tdx_export_date_parser import TdxExportDateParser


def _log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


class TestTdxExportDateParser(unittest.TestCase):
    def test_iso_date(self) -> None:
        s, want = "2024-01-15", 20240115
        got = TdxExportDateParser.parse_to_yyyymmdd_int(s)
        self.assertEqual(got, want)
        _log(f"[TdxExportDateParser][OK] test_iso_date: {s!r} -> {got} (expect {want})")

    def test_eight_digit(self) -> None:
        s, want = "20240115", 20240115
        got = TdxExportDateParser.parse_to_yyyymmdd_int(s)
        self.assertEqual(got, want)
        _log(f"[TdxExportDateParser][OK] test_eight_digit: {s!r} -> {got} (expect {want})")

    def test_with_time(self) -> None:
        s, want = "2024-01-15 15:00", 20240115
        got = TdxExportDateParser.parse_to_yyyymmdd_int(s)
        self.assertEqual(got, want)
        _log(f"[TdxExportDateParser][OK] test_with_time: {s!r} -> {got} (expect {want})")

    def test_empty(self) -> None:
        s = ""
        got = TdxExportDateParser.parse_to_yyyymmdd_int(s)
        self.assertIsNone(got)
        _log(f"[TdxExportDateParser][OK] test_empty: empty -> {got!r} (expect None)")


if __name__ == "__main__":
    # 直接运行本文件时默认带缓冲关闭，便于看到 print。
    unittest.main(buffer=False)

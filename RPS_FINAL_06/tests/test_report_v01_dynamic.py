#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import unittest

import rps_report_final_07 as m


class TestReportV01Dynamic(unittest.TestCase):
    def test_safe_ident(self) -> None:
        self.assertEqual(m._safe_ident("board_rps_daily", "x"), "board_rps_daily")
        self.assertEqual(m._safe_ident("bad;drop", "fallback"), "fallback")


if __name__ == "__main__":
    unittest.main()

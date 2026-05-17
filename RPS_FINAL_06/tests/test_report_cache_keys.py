#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import unittest

from RPS_FINAL_06 import report_cache_keys as rck


class TestReportCacheKeys(unittest.TestCase):
    def test_paths_count(self) -> None:
        paths = rck.extdata_dat_paths_for_cache(extdata_dir="X:/dummy")
        self.assertEqual(len(paths), 10)
        self.assertTrue(all("extdata_" in p for p in paths))

    def test_build_key_format(self) -> None:
        k = rck.build_report_cache_key(extdata_dir="X:/dummy")
        parts = k.split("|")
        self.assertEqual(len(parts), 3)
        self.assertEqual(parts[2], rck.REPORT_CACHE_MODULE_NAME)


if __name__ == "__main__":
    unittest.main()

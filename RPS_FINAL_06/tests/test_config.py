#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""RpsFinal06Config 行为测试。"""

import os
import unittest
from unittest.mock import patch

from RPS_FINAL_06.config import RpsFinal06Config


class TestRpsFinal06Config(unittest.TestCase):
    def test_class_constants_exist(self) -> None:
        self.assertTrue(RpsFinal06Config.DEFAULT_OUTPUT_HTML_FILENAME.endswith(".html"))
        self.assertEqual(RpsFinal06Config.REPORT_CACHE_MODULE_NAME, "RPS_FINAL_06")

    @patch.dict(os.environ, {}, clear=True)
    @patch("RPS_FINAL_06.config.load_project_config")
    def test_sqlserver_disabled_when_empty(self, mock_load) -> None:
        mock_load.return_value = {}
        cfg = RpsFinal06Config()
        self.assertFalse(cfg.is_sqlserver_enabled())
        self.assertFalse(cfg.sqlserver_enabled())

    @patch.dict(
        os.environ,
        {
            "RPS_SQLSERVER_HOST": "h",
            "RPS_SQLSERVER_DB": "d",
            "RPS_SQLSERVER_USER": "u",
            "RPS_SQLSERVER_PASSWORD": "p",
        },
        clear=True,
    )
    @patch("RPS_FINAL_06.config.load_project_config")
    def test_sqlserver_enabled_when_env_complete(self, mock_load) -> None:
        mock_load.return_value = {}
        cfg = RpsFinal06Config()
        self.assertTrue(cfg.is_sqlserver_enabled())

    @patch.dict(os.environ, {"RPS_ENABLE_SECTOR_STOCKS_IMPORT": "1"}, clear=True)
    @patch("RPS_FINAL_06.config.load_project_config")
    def test_sector_import_env_on(self, mock_load) -> None:
        mock_load.return_value = {}
        cfg = RpsFinal06Config()
        self.assertTrue(cfg.is_sector_constituents_import_enabled())


if __name__ == "__main__":
    unittest.main()

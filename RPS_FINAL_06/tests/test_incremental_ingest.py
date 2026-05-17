#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import unittest
from unittest.mock import patch

from RPS_FINAL_06.incremental_ingest import run_incremental_ingest


class TestIncrementalIngest(unittest.TestCase):
    @patch.dict(os.environ, {}, clear=True)
    @patch("RPS_FINAL_06.incremental_ingest.RpsFinal06Config")
    def test_skips_when_sql_disabled(self, mock_cfg_cls) -> None:
        cfg = mock_cfg_cls.return_value
        cfg.sqlserver_enabled.return_value = False
        r = run_incremental_ingest(include_board=False, include_stock=False, include_sector=False)
        self.assertFalse(r["ok"])
        self.assertTrue(any("SQL Server" in e for e in r["errors"]))


if __name__ == "__main__":
    unittest.main()

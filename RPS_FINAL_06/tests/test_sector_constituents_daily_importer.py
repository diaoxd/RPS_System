#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import unittest
from unittest.mock import patch

from RPS_FINAL_06.config import RpsFinal06Config
from RPS_FINAL_06.sector_constituents_daily_importer import SectorConstituentsDailyImporter


class TestSectorConstituentsDailyImporter(unittest.TestCase):
    def test_init_sets_table(self) -> None:
        with patch("RPS_FINAL_06.config.load_project_config", return_value={}):
            cfg = RpsFinal06Config()
        imp = SectorConstituentsDailyImporter(cfg)
        self.assertEqual(imp.table_name, cfg.sector_stocks_table)


if __name__ == "__main__":
    unittest.main()

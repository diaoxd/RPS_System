import types
import unittest
from unittest.mock import Mock, patch
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import web_app


class IncrementalIngestApiTests(unittest.TestCase):
    """测试 /api/db/incremental/trigger 接口参数解析与返回。"""

    def setUp(self):
        self.client = web_app.app.test_client()

    def test_get_default_flags_should_be_all_true(self):
        runner = Mock(
            return_value={
                "ok": True,
                "board_inserted": 0,
                "stock_inserted": 0,
                "sector_inserted": 0,
                "sector_ok": True,
                "elapsed_s": 0.01,
                "errors": [],
            }
        )
        fake_module = types.SimpleNamespace(run_incremental_ingest=runner)

        with patch("importlib.import_module", return_value=fake_module):
            resp = self.client.get("/api/db/incremental/trigger")

        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertIsInstance(payload, dict)
        self.assertTrue(payload.get("ok"))
        runner.assert_called_once_with(
            include_board=True,
            include_stock=True,
            include_sector=True,
            trade_date=None,
        )

    def test_get_query_flags_should_parse_bool_like_values(self):
        runner = Mock(
            return_value={
                "ok": True,
                "board_inserted": 0,
                "stock_inserted": 0,
                "sector_inserted": 0,
                "sector_ok": True,
                "elapsed_s": 0.01,
                "errors": [],
            }
        )
        fake_module = types.SimpleNamespace(run_incremental_ingest=runner)

        with patch("importlib.import_module", return_value=fake_module):
            resp = self.client.get("/api/db/incremental/trigger?board=0&stock=no&sector=on")

        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertTrue(payload.get("ok"))
        runner.assert_called_once_with(
            include_board=False,
            include_stock=False,
            include_sector=True,
            trade_date=None,
        )

    def test_post_json_flags_should_override_defaults(self):
        runner = Mock(
            return_value={
                "ok": True,
                "board_inserted": 1,
                "stock_inserted": 2,
                "sector_inserted": 3,
                "sector_ok": True,
                "elapsed_s": 0.02,
                "errors": [],
            }
        )
        fake_module = types.SimpleNamespace(run_incremental_ingest=runner)

        with patch("importlib.import_module", return_value=fake_module):
            resp = self.client.post(
                "/api/db/incremental/trigger",
                json={"board": "false", "stock": "true", "sector": "0"},
            )

        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertEqual(payload.get("stock_inserted"), 2)
        runner.assert_called_once_with(
            include_board=False,
            include_stock=True,
            include_sector=False,
            trade_date=None,
        )

    def test_get_should_pass_trade_date_2016_04_17_to_runner(self):
        runner = Mock(
            return_value={
                "ok": True,
                "board_inserted": 0,
                "stock_inserted": 0,
                "sector_inserted": 0,
                "sector_ok": True,
                "target_trade_date": "2016-04-17",
                "elapsed_s": 0.01,
                "errors": [],
            }
        )
        fake_module = types.SimpleNamespace(run_incremental_ingest=runner)

        with patch("importlib.import_module", return_value=fake_module):
            resp = self.client.get("/api/db/incremental/trigger?trade_date=2016-04-17")

        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertTrue(payload.get("ok"))
        self.assertEqual(payload.get("target_trade_date"), "2016-04-17")
        runner.assert_called_once_with(
            include_board=True,
            include_stock=True,
            include_sector=True,
            trade_date="2016-04-17",
        )

    def test_get_invalid_trade_date_should_return_error(self):
        runner = Mock(return_value={"ok": True})
        fake_module = types.SimpleNamespace(run_incremental_ingest=runner)

        with patch("importlib.import_module", return_value=fake_module):
            resp = self.client.get("/api/db/incremental/trigger?trade_date=20160417")

        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertFalse(payload.get("ok"))
        self.assertIn("invalid trade_date", payload.get("error", ""))
        runner.assert_not_called()

    def test_should_return_error_when_incremental_entry_missing(self):
        fake_module = types.SimpleNamespace()  # 不提供 run_incremental_ingest

        with patch("importlib.import_module", return_value=fake_module):
            resp = self.client.get("/api/db/incremental/trigger")

        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertFalse(payload.get("ok"))
        self.assertIn("run_incremental_ingest", payload.get("error", ""))


if __name__ == "__main__":
    unittest.main()

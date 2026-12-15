#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""App 端 30日互动粉丝录入与合并测试。"""
import json
import tempfile
import unittest
from pathlib import Path

from panel_metrics import app_metrics


class AppMetricsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "app_metrics.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_entry_writes_readable_history_and_replaces_same_time(self):
        app_metrics.add_entry(
            "sec_1", "示例账号二",
            {"captured_at": "2026-12-12", "interactive_fans_30d": 1234000,
             "fans_index": 2789000, "source": "app_screenshot"},
            file_path=self.path,
        )
        app_metrics.add_entry(
            "sec_1", "示例账号二",
            {"captured_at": "2026-12-12", "interactive_fans_30d": 8080000,
             "fans_index": 2789000, "source": "app_screenshot"},
            file_path=self.path,
        )
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(raw["schema"], app_metrics.SCHEMA_VERSION)
        entries = raw["accounts"]["sec_1"]["entries"]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["interactive_fans_30d"], 8080000)

    def test_load_skips_broken_entries_and_sorts_by_time(self):
        self.path.write_text(json.dumps({
            "accounts": {
                "sec_1": {
                    "nickname": "示例账号二",
                    "entries": [
                        {"captured_at": "2026-12-14", "interactive_fans_30d": 8100000},
                        {"captured_at": "bad", "interactive_fans_30d": 1},
                        {"captured_at": "2026-12-12T11:18:00+08:00", "interactive_fans_30d": 1234000},
                    ],
                },
                "sec_2": {"entries": []},
            },
        }), encoding="utf-8")
        metrics = app_metrics.load(file_path=self.path)
        self.assertEqual(list(metrics), ["sec_1"])
        entries = metrics["sec_1"]["entries"]
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["interactive_fans_30d"], 1234000)
        self.assertEqual(entries[1]["interactive_fans_30d"], 8100000)

    def test_summary_marks_delta_only_when_two_values_exist(self):
        item = {
            "nickname": "示例账号二",
            "entries": [
                {"captured_at": "2026-12-12", "interactive_fans_30d": 1164000},
                {"captured_at": "2026-12-13", "interactive_fans_30d": 1234000},
            ],
        }
        summary = app_metrics.summarize(item)
        self.assertEqual(summary["latest"]["interactive_fans_30d"], 1234000)
        self.assertEqual(summary["delta"], 70000)
        self.assertEqual(summary["count"], 2)

    def test_merge_attaches_metrics_by_sec_uid(self):
        metrics = {
            "sec_1": {
                "nickname": "示例账号二",
                "entries": [{"captured_at": "2026-12-12", "interactive_fans_30d": 1234000,
                             "fans_index": 2789000, "source": "app_screenshot"}],
            },
        }
        accounts = [{"sec_uid": "sec_1", "nickname": "示例账号二"}, {"sec_uid": "sec_2"}]
        app_metrics.merge_accounts(accounts, metrics)
        self.assertEqual(accounts[0]["app_metrics"]["latest"]["interactive_fans_30d"], 1234000)
        self.assertNotIn("app_metrics", accounts[1])


if __name__ == "__main__":
    unittest.main()

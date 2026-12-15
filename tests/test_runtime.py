import tempfile
import unittest
from pathlib import Path
from unittest import mock

from panel_metrics.collect.errors import CollectorError
from panel_metrics.db import Database
from panel_metrics.jobs.manager import CollectionManager


def _result(account_id: int, follower_count: int = 123) -> dict:
    return {
        "account_id": account_id,
        "ok": True,
        "nickname": "测试账号",
        "follower_count": follower_count,
        "signature": "测试签名",
        "avatar_url": "https://example.invalid/avatar.jpg",
        "videos": [
            {
                "aweme_id": "9001",
                "title": "测试视频",
                "create_time": 1700000000,
                "stats": {
                    "play_count": 100,
                    "digg_count": 10,
                    "comment_count": 2,
                    "share_count": 3,
                    "collect_count": 0,
                    "play_visible": 1,
                    "source": "douyin_web",
                },
            }
        ],
    }


class RuntimePersistenceContractTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db_path = Path(self.temp.name) / "runtime.db"
        self.db = Database(self.db_path)
        self.db.init()
        self.account = self.db.upsert_account(
            "7001", "https://v.douyin.com/example/", "测试账号"
        )

    def _manager(self):
        return CollectionManager(
            {"alert_enabled": False, "collect_mode": "browser",
             "cookie_file": str(Path(self.temp.name) / "missing-cookie.txt")},
            self.db,
        )

    def test_collect_disabled_blocks_cli_and_background(self):
        manager = CollectionManager({
            "alert_enabled": False,
            "collect_mode": "browser",
            "cookie_file": str(Path(self.temp.name) / "missing-cookie.txt"),
            "collect_enabled": False,
            "scheduler_enabled": False,
        }, self.db)
        started, message = manager.start()
        self.assertFalse(started)
        self.assertIn("本机采集已关闭", message)
        self.assertFalse(manager.running)
        self.assertIsNone(manager._thread)
        with self.assertRaises(CollectorError):
            manager.collect_once()
        status = manager.status()
        self.assertFalse(status["collect_enabled"])
        self.assertFalse(status["scheduler_enabled"])

    def test_cli_and_background_use_shared_persistence(self):
        manager = self._manager()
        account = self.db.list_accounts()[0]
        result = _result(account["id"])

        with mock.patch(
            "panel_metrics.jobs.manager.collect_accounts", return_value=[result]
        ) as collect:
            cli_results = manager.collect_once()
            manager.start()
            self.assertIsNotNone(manager._thread)
            manager._thread.join(timeout=3)
            self.assertFalse(manager._thread.is_alive())
            self.assertEqual(collect.call_count, 2)

        self.assertEqual(len(cli_results), 1)
        self.assertTrue(cli_results[0]["ok"])
        self.assertFalse(manager.running)
        runs = self.db.list_runs()
        self.assertEqual(len(runs), 2)
        self.assertTrue(all(run["status"] == "ok" and run["account_ok"] == 1 for run in runs))
        self.assertEqual(len(self.db.account_histories()[account["id"]]), 2)
        videos = self.db.videos(account["id"])
        self.assertEqual(len(videos), 1)
        self.assertEqual(len(self.db.video_histories()[videos[0]["aweme_id"]]), 2)
        self.assertEqual(self.db.list_accounts()[0]["last_status"], "ok")


if __name__ == "__main__":
    unittest.main()

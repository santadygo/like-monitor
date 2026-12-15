import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from panel_metrics.db import Database
from panel_metrics.hooks import seed as seed_sync


class SeedSyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db_path = self.root / "panel_metrics.db"
        self.db = Database(self.db_path)
        self.db.init()
        self.seed_path = self.root / "seed" / "accounts.json"
        self.seed_path.parent.mkdir()
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute(
                "INSERT INTO accounts (sec_uid,nickname,profile_url,created_at) VALUES (?,?,?,?)",
                ("sec-a", "账号 A", "https://www.douyin.com/user/sec-a", "2026-11-19T00:00:00+08:00"),
            )
            conn.commit()
        self.seed_path.write_text(json.dumps([
            {
                "sec_uid": "sec-a",
                "nickname": "旧名字",
                "profile_url": "https://www.douyin.com/user/sec-a",
                "enabled": True,
                "deleted": False,
            }
        ], ensure_ascii=False, indent=2), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_export_adds_local_account_and_updates_nickname(self):
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute(
                "INSERT INTO accounts (sec_uid,nickname,profile_url,created_at) VALUES (?,?,?,?)",
                ("sec-b", "账号 B", "https://www.douyin.com/user/sec-b", "2026-11-19T00:00:00+08:00"),
            )
            conn.commit()
        result = seed_sync.export_seed(self.db, self.seed_path)
        self.assertTrue(result["changed"])
        self.assertEqual(result["added"], 1)
        self.assertEqual(result["updated"], 1)
        data = json.loads(self.seed_path.read_text(encoding="utf-8"))
        self.assertEqual([row["sec_uid"] for row in data], ["sec-a", "sec-b"])
        self.assertEqual(data[0]["nickname"], "账号 A")

    def test_export_without_changes_does_not_rewrite(self):
        # 把本地昵称和 seed 对齐后，第二次导出应判断为无变化。
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute("UPDATE accounts SET nickname='旧名字' WHERE sec_uid='sec-a'")
            conn.commit()
        result = seed_sync.export_seed(self.db, self.seed_path)
        self.assertFalse(result["changed"])


if __name__ == "__main__":
    unittest.main()

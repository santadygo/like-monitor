import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from panel_metrics.db import Database
from panel_metrics.hooks import state_sync as remote_sync


class RemoteSyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.data = self.root / "data"
        self.data.mkdir()
        self.local = self.data / "panel_metrics.db"
        self.remote = self.data / "remote.db"
        Database(self.local).init()
        Database(self.remote).init()
        with closing(sqlite3.connect(self.local)) as conn:
            conn.execute(
                "INSERT INTO accounts (sec_uid,nickname,profile_url,enabled,group_name,tags,created_at,last_collected_at,last_status) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                ("sec-a", "测试账号", "https://www.douyin.com/user/sec-a", 1,
                 "女明星", "重点", "2026-11-18T00:00:00+08:00",
                 "2026-11-18T17:00:00+08:00", "ok"),
            )
            conn.execute(
                "INSERT INTO runs (started_at,finished_at,trigger,status,account_total,account_ok,account_failed,message) "
                "VALUES (?,?,?,?,?,?,?,?)",
                ("2026-11-18T16:59:00+08:00", "2026-11-18T17:00:00+08:00", "schedule", "ok", 1, 1, 0, "ok"),
            )
            conn.commit()
        with closing(sqlite3.connect(self.remote)) as conn:
            conn.execute(
                "INSERT INTO accounts (sec_uid,nickname,profile_url,enabled,group_name,tags,created_at,last_collected_at,last_status) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                ("sec-a", "测试账号", "https://www.douyin.com/user/sec-a", 1,
                 "", "", "2026-11-18T00:00:00+08:00",
                 "2026-11-18T18:00:00+08:00", "ok"),
            )
            conn.execute(
                "INSERT INTO runs (started_at,finished_at,trigger,status,account_total,account_ok,account_failed,message) "
                "VALUES (?,?,?,?,?,?,?,?)",
                ("2026-11-18T17:59:00+08:00", "2026-11-18T18:00:00+08:00", "schedule", "ok", 1, 1, 0, "ok"),
            )
            conn.commit()

    def tearDown(self):
        self.tmp.cleanup()

    def test_sync_replaces_newer_data_and_keeps_account_meta(self):
        with patch.object(remote_sync.config, "DATA_DIR", self.data), \
                patch.object(remote_sync, "_fetch_state_db", return_value=self.remote):
            result = remote_sync.sync_from_state(self.local, self.root)
        self.assertTrue(result["synced"])
        self.assertTrue(result["backup"].startswith("panel_metrics-before-sync-"))
        with closing(sqlite3.connect(self.local)) as conn:
            account = conn.execute(
                "SELECT group_name,tags,enabled FROM accounts WHERE sec_uid='sec-a'"
            ).fetchone()
            runs = conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
        self.assertEqual(account, ("女明星", "重点", 1))
        self.assertEqual(runs, 1)

    def test_sync_does_not_overwrite_newer_local(self):
        with patch.object(remote_sync.config, "DATA_DIR", self.data), \
                patch.object(remote_sync, "_fetch_state_db", return_value=self.remote):
            # 把远端改回更早的时间，确认本地不被覆盖。
            with closing(sqlite3.connect(self.remote)) as conn:
                conn.execute("UPDATE runs SET finished_at='2026-11-18T10:00:00+08:00'")
                conn.commit()
            result = remote_sync.sync_from_state(self.local, self.root)
        self.assertFalse(result["synced"])
        with closing(sqlite3.connect(self.local)) as conn:
            finished = conn.execute("SELECT finished_at FROM runs").fetchone()[0]
        self.assertEqual(finished, "2026-11-18T17:00:00+08:00")


    def test_git_retries_without_proxy_on_tls_error(self):
        first = type("Proc", (), {"returncode": 128, "stdout": b"", "stderr": b"TLS connect error"})()
        second = type("Proc", (), {"returncode": 0, "stdout": b"ok", "stderr": b""})()
        with patch.object(remote_sync, "find_git", return_value="git"), \
                patch.object(remote_sync.subprocess, "run", side_effect=[first, second]) as run:
            result = remote_sync.git(self.root, ["fetch", "origin", "state"])
        self.assertEqual(result.stdout, b"ok")
        self.assertEqual(run.call_count, 2)
        self.assertIn("-c", run.call_args_list[1].args[0])
        self.assertIn("http.proxy=", run.call_args_list[1].args[0])

    def test_force_sync_overwrites_newer_local_but_keeps_meta(self):
        with patch.object(remote_sync.config, "DATA_DIR", self.data), \
                patch.object(remote_sync, "_fetch_state_db", return_value=self.remote):
            with closing(sqlite3.connect(self.remote)) as conn:
                conn.execute("UPDATE runs SET finished_at='2026-11-18T10:00:00+08:00'")
                conn.execute("UPDATE accounts SET last_collected_at='2026-11-18T10:00:00+08:00'")
                conn.commit()
            result = remote_sync.sync_from_state(self.local, self.root, force=True)
        self.assertTrue(result["synced"])
        self.assertIn("强制以云端为准", result["message"])
        with closing(sqlite3.connect(self.local)) as conn:
            finished = conn.execute("SELECT finished_at FROM runs").fetchone()[0]
            account = conn.execute(
                "SELECT group_name,tags,enabled FROM accounts WHERE sec_uid='sec-a'"
            ).fetchone()
        self.assertEqual(finished, "2026-11-18T10:00:00+08:00")
        self.assertEqual(account, ("女明星", "重点", 1))

    def test_force_sync_still_blocks_local_only_account(self):
        with closing(sqlite3.connect(self.local)) as conn:
            conn.execute(
                "INSERT INTO accounts (sec_uid,nickname,profile_url,enabled,group_name,tags,created_at,last_collected_at,last_status) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                ("sec-local", "本地新账号", "https://www.douyin.com/user/sec-local", 1,
                 "", "", "2026-11-18T00:00:00+08:00", "", ""),
            )
            conn.commit()
        with patch.object(remote_sync.config, "DATA_DIR", self.data), \
                patch.object(remote_sync, "_fetch_state_db", return_value=self.remote):
            with self.assertRaises(remote_sync.RemoteSyncError):
                remote_sync.sync_from_state(self.local, self.root, force=True)


    def test_sync_blocks_when_local_has_unsynced_account(self):
        with closing(sqlite3.connect(self.local)) as conn:
            conn.execute(
                "INSERT INTO accounts (sec_uid,nickname,profile_url,enabled,group_name,tags,created_at,last_collected_at,last_status) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                ("sec-local", "本地新账号", "https://www.douyin.com/user/sec-local", 1,
                 "", "", "2026-11-18T00:00:00+08:00",
                 "", ""),
            )
            conn.commit()
        with patch.object(remote_sync.config, "DATA_DIR", self.data), \
                patch.object(remote_sync, "_fetch_state_db", return_value=self.remote):
            with self.assertRaises(remote_sync.RemoteSyncError):
                remote_sync.sync_from_state(self.local, self.root)
        with closing(sqlite3.connect(self.local)) as conn:
            count = conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
        self.assertEqual(count, 2)


    def test_sync_preserves_local_xhs_account_when_remote_lacks_it(self):
        Database(self.local).upsert_xhs_account({
            "user_id": "8d3e5f7a9b1c2d3e4f5a6b7c",
            "nickname": "示例账号一",
            "profile_url": "https://www.xiaohongshu.com/user/profile/8d3e5f7a9b1c2d3e4f5a6b7c",
        })
        with patch.object(remote_sync.config, "DATA_DIR", self.data), \
                patch.object(remote_sync, "_fetch_state_db", return_value=self.remote):
            result = remote_sync.sync_from_state(self.local, self.root, force=True)
        self.assertTrue(result["synced"])
        with closing(sqlite3.connect(self.local)) as conn:
            row = conn.execute(
                "SELECT nickname, user_id FROM xhs_accounts WHERE user_id=?",
                ("8d3e5f7a9b1c2d3e4f5a6b7c",),
            ).fetchone()
            runs = conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
        self.assertEqual(row, ("示例账号一", "8d3e5f7a9b1c2d3e4f5a6b7c"))
        self.assertEqual(runs, 1)


if __name__ == "__main__":
    unittest.main()

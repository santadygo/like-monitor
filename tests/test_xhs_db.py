#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""小红书数据层测试：账号、笔记、快照与批次平台。"""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from panel_metrics.db import Database

NOTE_ID = "7c2d4e6f8a9b0c1d2e3f4a5e"


class XhsDbTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "test.db")
        self.db.init()

    def tearDown(self):
        self.tmp.cleanup()

    def _profile(self):
        return {
            "user_id": "5f1c2a3b4c5d6e7f8091a2b3",
            "red_id": "zhaigege001",
            "nickname": "Z宅哥哥",
            "avatar_url": "https://a/avatar.jpg",
            "profile_url": "https://www.xiaohongshu.com/user/profile/5f1c2a3b4c5d6e7f8091a2b3",
            "description": "简介",
            "ip_location": "福建",
            "follower_count": 109,
            "following_count": 271,
            "liked_count": 1217,
            "collected_count": 378,
            "liked_collected_count": 1595,
            "posted_count": 52,
        }

    def _note(self, title="标题"):
        return {
            "note_id": NOTE_ID,
            "title": title,
            "content": "正文",
            "author_id": "5f1c2a3b4c5d6e7f8091a2b3",
            "author_name": "Z宅哥哥",
            "author_avatar": "https://a/avatar.jpg",
            "create_time": 100,
            "note_type": "normal",
            "cover_url": "https://a/cover.jpg",
            "share_url": f"https://www.xiaohongshu.com/explore/{NOTE_ID}",
            "image_urls": ["https://a/1.jpg"],
            "video_url": "",
            "tags": ["露营"],
            "stats": {
                "liked_count": 10,
                "collected_count": 2,
                "comment_count": 3,
                "share_count": 1,
                "source": "xhs_web",
            },
        }

    def test_account_note_and_snapshot_history(self):
        account = self.db.upsert_xhs_account(self._profile())
        self.assertEqual(account["user_id"], "5f1c2a3b4c5d6e7f8091a2b3")
        self.assertEqual(account["follower_count"], 109)
        note = self._note("第一版")
        note["account_id"] = int(account["id"])
        self.db.upsert_xhs_note(note)

        run1 = self.db.create_run("manual", 1, platform="xhs")
        self.db.insert_xhs_note_snapshot(NOTE_ID, run1, self._note()["stats"])
        self.db.insert_xhs_account_snapshot(int(account["id"]), run1, self._profile())
        self.db.finish_run(run1, "ok", 1, 0)
        run2 = self.db.create_run("manual", 1, platform="xhs")
        self.db.insert_xhs_note_snapshot(NOTE_ID, run2, {
            "liked_count": 20, "collected_count": 4,
            "comment_count": 5, "share_count": 2,
        })
        self.db.finish_run(run2, "ok", 1, 0)

        notes = self.db.xhs_notes(account_id=int(account["id"]))
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["title"], "第一版")
        self.assertEqual(notes[0]["account_id"], int(account["id"]))
        self.assertEqual(notes[0]["latest"]["liked_count"], 20)
        self.assertEqual(notes[0]["previous"]["liked_count"], 10)
        self.assertEqual(notes[0]["snapshot_count"], 2)
        self.assertEqual(notes[0]["image_urls"], ["https://a/1.jpg"])
        self.assertEqual(notes[0]["tags"], ["露营"])

        history = self.db.xhs_note_snapshots(NOTE_ID)
        self.assertEqual([item["liked_count"] for item in history], [10, 20])
        accounts = self.db.list_xhs_accounts()
        self.assertEqual(accounts[0]["note_count"], 1)
        self.assertEqual(len(self.db.xhs_account_snapshots(int(account["id"]))), 1)
        stats = self.db.xhs_stats()
        self.assertEqual(stats["accounts"], 1)
        self.assertEqual(stats["notes"], 1)
        self.assertEqual(stats["snapshots"], 2)
        run = self.db.find_run(run2)
        self.assertEqual(run["platform"], "xhs")

    def test_upsert_account_updates_profile_and_counts(self):
        account = self.db.upsert_xhs_account(self._profile())
        changed = self._profile()
        changed["nickname"] = "新昵称"
        changed["follower_count"] = 200
        updated = self.db.upsert_xhs_account(changed)
        self.assertEqual(updated["id"], account["id"])
        self.assertEqual(updated["nickname"], "新昵称")
        self.assertEqual(updated["follower_count"], 200)
        minimal = self.db.upsert_xhs_account({
            "user_id": account["user_id"],
            "profile_url": account["profile_url"],
        })
        self.assertEqual(minimal["nickname"], "新昵称")
        self.assertEqual(minimal["follower_count"], 200)
        self.assertEqual(len(self.db.list_xhs_accounts()), 1)

    def test_delete_account_cascades_notes_and_snapshots(self):
        account = self.db.upsert_xhs_account(self._profile())
        account_id = int(account["id"])
        note = self._note()
        note["account_id"] = account_id
        self.db.upsert_xhs_note(note)
        run_id = self.db.create_run("manual", 1, platform="xhs")
        self.db.insert_xhs_account_snapshot(account_id, run_id, self._profile())
        self.assertTrue(self.db.delete_xhs_account(account_id))
        self.assertEqual(self.db.list_xhs_accounts(), [])
        self.assertEqual(self.db.xhs_notes(), [])
        self.assertEqual(self.db.xhs_account_snapshots(account_id), [])

    def test_upsert_keeps_detail_fields_and_merges_images(self):
        account = self.db.upsert_xhs_account(self._profile())
        note = self._note("卡片")
        note["account_id"] = int(account["id"])
        self.db.upsert_xhs_note(note)
        rich = self._note("详情")
        rich["account_id"] = int(account["id"])
        rich["content"] = "完整正文"
        rich["image_urls"] = ["https://a/2.jpg"]
        rich["tags"] = ["南京"]
        rich["video_url"] = "https://video/a.mp4"
        self.db.upsert_xhs_note(rich)
        note = self.db.xhs_notes(account_id=int(account["id"]))[0]
        self.assertEqual(note["title"], "详情")
        self.assertEqual(note["content"], "完整正文")
        self.assertEqual(note["image_urls"], ["https://a/1.jpg", "https://a/2.jpg"])
        self.assertEqual(note["tags"], ["露营", "南京"])
        self.assertEqual(note["video_url"], "https://video/a.mp4")

    def test_old_xhs_notes_table_gets_account_id_migration(self):
        old_path = Path(self.tmp.name) / "old.db"
        conn = sqlite3.connect(old_path)
        try:
            conn.execute(
                "CREATE TABLE xhs_notes (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "note_id TEXT NOT NULL UNIQUE, title TEXT, content TEXT, author_id TEXT, "
                "author_name TEXT, author_avatar TEXT, create_time INTEGER NOT NULL DEFAULT 0, "
                "note_type TEXT NOT NULL DEFAULT 'normal', cover_url TEXT, share_url TEXT, "
                "image_urls TEXT NOT NULL DEFAULT '[]', video_url TEXT, "
                "tags TEXT NOT NULL DEFAULT '[]', first_seen_at TEXT NOT NULL, "
                "last_seen_at TEXT NOT NULL)"
            )
            conn.commit()
        finally:
            conn.close()
        db = Database(old_path)
        db.init()
        conn = db.connect()
        try:
            columns = {
                row[1] for row in conn.execute("PRAGMA table_info(xhs_notes)").fetchall()
            }
        finally:
            conn.close()
        self.assertIn("account_id", columns)

    def test_old_runs_table_gets_platform_migration(self):
        old_path = Path(self.tmp.name) / "old.db"
        conn = sqlite3.connect(old_path)
        try:
            conn.execute(
                "CREATE TABLE runs (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "started_at TEXT NOT NULL, finished_at TEXT, trigger TEXT NOT NULL, "
                "status TEXT NOT NULL, account_total INTEGER NOT NULL DEFAULT 0, "
                "account_ok INTEGER NOT NULL DEFAULT 0, "
                "account_failed INTEGER NOT NULL DEFAULT 0, message TEXT)"
            )
            conn.commit()
        finally:
            conn.close()
        db = Database(old_path)
        db.init()
        conn = db.connect()
        try:
            columns = {
                row[1] for row in conn.execute("PRAGMA table_info(runs)").fetchall()
            }
        finally:
            conn.close()
        self.assertIn("platform", columns)
        run_id = db.create_run("legacy", 1)
        self.assertEqual(db.find_run(run_id)["platform"], "douyin")


if __name__ == "__main__":
    unittest.main()

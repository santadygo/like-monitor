#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""小红书账号采集编排测试：假客户端驱动，不访问网络。"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from panel_metrics.collect.errors import CollectorError
from panel_metrics.db import Database
from panel_metrics.jobs.xhs_manager import XhsCollectionManager

NOTE_ID = "7c2d4e6f8a9b0c1d2e3f4a5e"


def make_note(note_id=NOTE_ID, liked=10):
    return {
        "note_id": note_id,
        "title": "露营笔记",
        "content": "正文",
        "author_id": "u1",
        "author_name": "作者",
        "author_avatar": "",
        "create_time": 100,
        "note_type": "normal",
        "cover_url": "https://a/cover.jpg",
        "share_url": f"https://www.xiaohongshu.com/explore/{note_id}",
        "image_urls": ["https://a/1.jpg"],
        "video_url": "",
        "tags": ["露营"],
        "stats": {
            "liked_count": liked,
            "collected_count": 2,
            "comment_count": 3,
            "share_count": 1,
            "source": "xhs_web",
        },
        "detail_ok": True,
    }


def make_profile(user_id="u1", nickname="作者"):
    return {
        "user_id": user_id,
        "profile_url": f"https://www.xiaohongshu.com/user/profile/{user_id}",
        "nickname": nickname,
        "avatar_url": "https://a/avatar.jpg",
        "red_id": "red1",
        "description": "",
        "ip_location": "福建",
        "follower_count": 109,
        "following_count": 271,
        "liked_count": 1217,
        "collected_count": 378,
        "liked_collected_count": 1595,
        "posted_count": 52,
    }


class FakeClient:
    def __init__(self, cookie, cfg, logger=None):
        self.cookie = cookie
        self.cfg = cfg
        self.log = logger

    def collect_account(self, user_id, limit=3, with_detail=True):
        if user_id == "fail":
            raise CollectorError("模拟失败")
        notes = [
            make_note("7c2d4e6f8a9b0c1d2e3f4a5e", 10),
            make_note("7c2d4e6f8a9b0c1d2e3f4a5f", 11),
            make_note("7c2d4e6f8a9b0c1d2e3f4a59", 12),
        ][:limit]
        return {"profile": make_profile(user_id), "notes": notes}


class XhsManagerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        cookie = root / "cookie.txt"
        cookie.write_text("a1=test; web_session=secret", encoding="utf-8")
        self.cfg = {
            "xhs_cookie_file": str(cookie),
            "xhs_log_path": str(root / "logs" / "xhs.log"),
            "xhs_note_limit": 3,
        }
        self.db = Database(root / "test.db")
        self.db.init()

    def tearDown(self):
        self.tmp.cleanup()

    def test_collect_and_delta(self):
        self.db.upsert_xhs_account({
            "user_id": "u1",
            "profile_url": "https://www.xiaohongshu.com/user/profile/u1",
        })
        manager = XhsCollectionManager(self.cfg, self.db, client_factory=FakeClient)
        results = manager.collect_once()
        self.assertTrue(results[0]["ok"])
        self.assertEqual(len(results[0]["notes"]), 3)
        notes = self.db.xhs_notes()
        self.assertEqual(len(notes), 3)
        self.assertEqual(notes[0]["title"], "露营笔记")
        self.assertEqual(notes[0]["latest"]["liked_count"], 12)
        self.assertEqual(notes[0]["account_id"], 1)
        self.assertEqual(self.db.list_runs(platform="xhs")[0]["platform"], "xhs")
        self.assertEqual(self.db.list_xhs_accounts()[0]["nickname"], "作者")
        self.assertEqual(self.db.list_xhs_accounts()[0]["note_count"], 3)
        self.assertEqual(len(self.db.xhs_account_snapshots(1)), 1)
        log = Path(self.cfg["xhs_log_path"]).read_text(encoding="utf-8")
        self.assertIn("xhs account=作者", log)
        self.assertNotIn("secret", log)

        # 再跑一轮，验证 latest/previous 增量。
        manager.collect_once()
        notes = self.db.xhs_notes(account_id=1)
        self.assertEqual(notes[0]["latest"]["liked_count"], 12)
        self.assertEqual(notes[0]["previous"]["liked_count"], 12)
        self.assertEqual(notes[0]["snapshot_count"], 2)
        self.assertEqual(len(self.db.xhs_account_snapshots(1)), 2)

    def test_failed_account_is_isolated(self):
        self.db.upsert_xhs_account({
            "user_id": "u1",
            "profile_url": "https://www.xiaohongshu.com/user/profile/u1",
        })
        self.db.upsert_xhs_account({
            "user_id": "fail",
            "profile_url": "https://www.xiaohongshu.com/user/profile/fail",
        })
        manager = XhsCollectionManager(self.cfg, self.db, client_factory=FakeClient)
        results = manager.collect_once()
        self.assertEqual(sum(1 for item in results if item["ok"]), 1)
        self.assertEqual(sum(1 for item in results if not item["ok"]), 1)
        run = self.db.list_runs(platform="xhs")[0]
        self.assertEqual(run["status"], "partial")
        self.assertEqual(run["account_ok"], 1)
        self.assertEqual(run["account_failed"], 1)

    def test_no_account_or_cookie(self):
        manager = XhsCollectionManager(self.cfg, self.db, client_factory=FakeClient)
        with self.assertRaises(CollectorError):
            manager.collect_once()
        self.db.upsert_xhs_account({
            "user_id": "u1",
            "profile_url": "https://www.xiaohongshu.com/user/profile/u1",
        })
        with mock.patch(
            "panel_metrics.jobs.xhs_manager.config.read_xhs_cookie",
            return_value="",
        ):
            manager = XhsCollectionManager(self.cfg, self.db, client_factory=FakeClient)
            with self.assertRaises(CollectorError) as raised:
                manager.collect_once()
            self.assertIn("Cookie", str(raised.exception))


if __name__ == "__main__":
    unittest.main()

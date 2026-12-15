#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""数据层测试：账号、视频、快照、级联删除。"""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from panel_metrics.db import Database


class DbTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "test.db"
        self.db = Database(self.path)
        self.db.init()

    def tearDown(self):
        self.tmp.cleanup()

    def test_snapshot_history_and_delta(self):
        acc = self.db.upsert_account(
            "MS4wLjABAAAA_test", "https://www.douyin.com/user/x", "测试账号"
        )
        video = {
            "aweme_id": "111",
            "title": "第一条",
            "cover_url": "https://example.com/c.jpg",
            "share_url": "https://www.douyin.com/video/111",
            "create_time": 100,
            "duration_ms": 12000,
            "is_top": False,
        }
        vid = self.db.upsert_video(acc["id"], video)
        run1 = self.db.create_run("manual", 1)
        self.db.insert_snapshot(vid, run1, {
            "play_count": 0, "play_visible": False,
            "digg_count": 10, "comment_count": 2, "share_count": 1, "collect_count": 3,
        })
        self.db.finish_run(run1, "ok", 1, 0)

        run2 = self.db.create_run("manual", 1)
        self.db.insert_snapshot(vid, run2, {
            "play_count": 0, "play_visible": False,
            "digg_count": 15, "comment_count": 2, "share_count": 4, "collect_count": 3,
        })
        self.db.finish_run(run2, "ok", 1, 0)

        videos = self.db.latest_videos(acc["id"], 3)
        self.assertEqual(len(videos), 1)
        self.assertEqual(videos[0]["latest"]["digg_count"], 15)
        self.assertEqual(videos[0]["previous"]["digg_count"], 10)
        self.assertEqual(videos[0]["snapshot_count"], 2)
        self.assertFalse(videos[0]["latest"]["play_visible"])

        snaps = self.db.video_snapshots("111")
        self.assertEqual([s["digg_count"] for s in snaps], [10, 15])

        stats = self.db.stats()
        self.assertEqual(stats["accounts"], 1)
        self.assertEqual(stats["videos"], 1)
        self.assertEqual(stats["snapshots"], 2)

    def test_top_three_ordering(self):
        acc = self.db.upsert_account("MS4wLjABAAAA_t", "https://www.douyin.com/user/t")
        for i in range(5):
            self.db.upsert_video(acc["id"], {
                "aweme_id": str(i), "title": f"v{i}", "create_time": 100 + i,
            })
        videos = self.db.latest_videos(acc["id"], 3)
        self.assertEqual([v["aweme_id"] for v in videos], ["4", "3", "2"])
        self.assertIsNone(videos[0]["latest"])

    def test_account_follower_history(self):
        acc = self.db.upsert_account("MS4wLjABAAAA_f", "https://www.douyin.com/user/f")
        run1 = self.db.create_run("manual", 1)
        self.db.insert_account_snapshot(acc["id"], run1, {
            "follower_count": 100,
            "following_count": 5,
        })
        run2 = self.db.create_run("manual", 1)
        self.db.insert_account_snapshot(acc["id"], run2, {
            "follower_count": 120,
            "following_count": 6,
        })
        summary = self.db.account_follower_summary(acc["id"])
        self.assertEqual(summary["latest"]["follower_count"], 120)
        self.assertEqual(summary["previous"]["follower_count"], 100)
        self.assertEqual(summary["snapshot_count"], 2)
        self.assertEqual(
            [s["follower_count"] for s in self.db.account_snapshots(acc["id"])],
            [100, 120],
        )
        self.db.delete_account(acc["id"])
        self.assertEqual(self.db.account_snapshots(acc["id"]), [])

    def test_snapshot_limit_keeps_latest_300(self):
        acc = self.db.upsert_account("MS4wLjABAAAA_l", "https://www.douyin.com/user/l")
        vid = self.db.upsert_video(acc["id"], {
            "aweme_id": "333", "title": "长历史", "create_time": 100,
        })
        run = self.db.create_run("manual", 1)
        with closing(sqlite3.connect(self.path)) as conn:
            for i in range(305):
                conn.execute(
                    "INSERT INTO snapshots (video_id,run_id,collected_at,digg_count,play_visible) "
                    "VALUES (?,?,?,?,0)",
                    (vid, 1000 + i, f"2026-11-01T00:{i // 60:02d}:{i % 60:02d}+08:00", i),
                )
            conn.commit()
        snaps = self.db.video_snapshots("333")
        self.assertEqual(len(snaps), 300)
        self.assertEqual(snaps[0]["digg_count"], 5)
        self.assertEqual(snaps[-1]["digg_count"], 304)
        self.assertEqual([s["digg_count"] for s in self.db.video_snapshots("333", limit=None)],
                         list(range(305)))

    def test_prune_video_snapshots_keeps_latest_300(self):
        acc = self.db.upsert_account("MS4wLjABAAAA_p", "https://www.douyin.com/user/p")
        vid = self.db.upsert_video(acc["id"], {
            "aweme_id": "444", "title": "待清理", "create_time": 100,
        })
        with closing(sqlite3.connect(self.path)) as conn:
            for i in range(305):
                conn.execute(
                    "INSERT INTO snapshots (video_id,run_id,collected_at,digg_count,play_visible) "
                    "VALUES (?,?,?,?,0)",
                    (vid, 2000 + i, f"2026-11-02T00:{i // 60:02d}:{i % 60:02d}+08:00", i),
                )
            conn.commit()
        removed = self.db.prune_video_snapshots(vid)
        self.assertEqual(removed, 5)
        rows = self.db.video_snapshots("444", limit=None)
        self.assertEqual(len(rows), 300)
        self.assertEqual(rows[0]["digg_count"], 5)
        self.assertEqual(rows[-1]["digg_count"], 304)

    def test_dashboard_matches_individual_loaders(self):
        accounts = [
            self.db.upsert_account(uid, f"https://www.douyin.com/user/{uid}", uid)
            for uid in ("batch-a", "batch-b", "batch-empty")
        ]
        for account_index, account in enumerate(accounts[:2]):
            for video_index in range(4):
                video = self.db.upsert_video(account["id"], {
                    "aweme_id": f"{account_index}-{video_index}",
                    "create_time": 100 + video_index,
                })
                for run_index in range(3):
                    run = self.db.create_run("manual", 1)
                    self.db.insert_snapshot(video, run, {
                        "digg_count": account_index * 100 + video_index * 10 + run_index,
                    })
            for follower in (100, 120, 140):
                run = self.db.create_run("manual", 1)
                self.db.insert_account_snapshot(account["id"], run, {
                    "follower_count": follower + account_index,
                })

        actual = self.db.dashboard(top_n=2)
        expected = []
        for account in self.db.list_accounts():
            row = dict(account)
            row["videos"] = self.db.latest_videos(account["id"], limit=2)
            row["followers"] = self.db.account_follower_summary(account["id"])
            expected.append(row)
        self.assertEqual(actual, expected)
        self.assertEqual(self.db.dashboard(top_n=0), [
            {**account, "videos": [], "followers": self.db.account_follower_summary(account["id"])}
            for account in self.db.list_accounts()
        ])

    def test_cascade_delete(self):
        acc = self.db.upsert_account("MS4wLjABAAAA_d", "https://www.douyin.com/user/d")
        vid = self.db.upsert_video(acc["id"], {
            "aweme_id": "222", "title": "x", "create_time": 100,
        })
        run = self.db.create_run("manual", 1)
        self.db.insert_snapshot(vid, run, {"digg_count": 1, "play_visible": False})
        self.assertTrue(self.db.delete_account(acc["id"]))
        self.assertEqual(self.db.list_accounts(), [])
        self.assertIsNone(self.db.get_video("222"))
        self.assertEqual(self.db.video_snapshots("222"), [])


if __name__ == "__main__":
    unittest.main()

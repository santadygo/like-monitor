#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""数据健康与新作品 / 相对表现测试。"""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from panel_metrics import config
from panel_metrics.db import Database
from panel_metrics.insights import health, highlights

CST = timezone(timedelta(hours=8))


class HealthHighlightsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "monitor.db"
        self.db = Database(self.path)
        self.db.init()
        self.cfg = dict(config.DEFAULTS)
        self.cfg["db_path"] = str(self.path)
        self.cfg["top_n"] = 3
        self.cfg["video_stats_grace_hours"] = 24
        self.now = datetime(2026, 11, 23, 12, 0, tzinfo=CST)
        self.acc = self.db.upsert_account(
            "MS4wLjABAAAA_h", "https://www.douyin.com/user/h", "健康账号"
        )
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute(
                "UPDATE accounts SET last_status='ok', last_collected_at=? WHERE id=?",
                ((self.now - timedelta(minutes=8)).isoformat(timespec="seconds"), self.acc["id"]),
            )
            conn.execute(
                "INSERT INTO account_snapshots "
                "(account_id,run_id,collected_at,follower_count,following_count,source) "
                "VALUES (?,?,?,?,?,?)",
                (self.acc["id"], 0,
                 (self.now - timedelta(minutes=8)).isoformat(timespec="seconds"),
                 1000, 10, "douyin_web"),
            )
            conn.commit()

    def tearDown(self):
        self.tmp.cleanup()

    def _video(self, aweme_id, create_at, first_seen_at, points):
        video = self.db.upsert_video(self.acc["id"], {
            "aweme_id": aweme_id, "title": aweme_id, "create_time": int(create_at.timestamp()),
            "share_url": f"https://www.douyin.com/video/{aweme_id}",
        })
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute(
                "UPDATE videos SET first_seen_at=? WHERE id=?",
                (first_seen_at.isoformat(timespec="seconds"), video),
            )
            for index, (at, value) in enumerate(points):
                conn.execute(
                    "INSERT INTO snapshots (video_id,run_id,collected_at,digg_count,"
                    "comment_count,share_count,collect_count,play_visible) VALUES (?,?,?,?,?,?,?,0)",
                    (video, 2000 + index, at.isoformat(timespec="seconds"), value, 0, 0, 0),
                )
            conn.commit()
        return video

    def test_health_reports_fresh_account(self):
        result = health.build(self.db, self.cfg, self.db.dashboard(top_n=3), now=self.now)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["counts"]["ok"], 1)
        self.assertEqual(result["accounts"][0]["health"], "ok")
        self.assertEqual(result["accounts"][0]["follower_count"], 1000)
        self.assertEqual(result["accounts"][0]["follower_source"], "douyin_web")

    def test_new_video_and_breakout_relative_to_account_median(self):
        self._video(
            "new-hit", self.now - timedelta(hours=6), self.now - timedelta(hours=5),
            [(self.now - timedelta(hours=5), 0), (self.now, 200)],
        )
        self._video(
            "old-steady", self.now - timedelta(hours=40), self.now - timedelta(days=4),
            [(self.now - timedelta(hours=25), 100), (self.now, 100)],
        )
        result = highlights.build(self.db, self.cfg, now=self.now)
        self.assertEqual([v["aweme_id"] for v in result["new_videos"]], ["new-hit"])
        breakout = {v["aweme_id"]: v for v in result["breakouts"]}
        self.assertIn("new-hit", breakout)
        self.assertEqual(breakout["new-hit"]["interactions_24h"], 200)
        self.assertGreaterEqual(breakout["new-hit"]["lift"], 1.5)
        relative = result["accounts"][0]
        self.assertGreater(relative["interactions_per_10k"], 0)
        self.assertEqual(relative["interactions_7d"], 200)

    def test_zero_interaction_account_has_no_top_lift(self):
        for index in range(3):
            self._video(
                f"flat-{index}", self.now - timedelta(hours=6), self.now - timedelta(hours=5),
                [(self.now - timedelta(hours=5), 0), (self.now, 0)],
            )
        result = highlights.build(self.db, self.cfg, now=self.now)
        relative = result["accounts"][0]
        self.assertEqual(relative["median_24h"], 0)
        self.assertIsNone(relative["top_lift"])
        self.assertEqual(result["breakouts"], [])


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""新增功能测试：粉丝口径隔离、账号启停/分组、排行、报告、告警。"""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from panel_metrics.db import Database
from panel_metrics.hooks import alerts
from panel_metrics.insights import rankings, reports

CST = timezone(timedelta(hours=8))


class FeatureTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "feature.db"
        self.db = Database(self.path)
        self.db.init()

    def tearDown(self):
        self.tmp.cleanup()

    def _account(self, name="测试账号"):
        return self.db.upsert_account(
            f"MS4wLjABAAAA_{name}", f"https://www.douyin.com/user/{name}", name,
            group_name="女明星", tags="重点,待观察",
        )

    def _video(self, account_id, aweme_id="1001", title="作品", create_time=100):
        return self.db.upsert_video(account_id, {
            "aweme_id": aweme_id,
            "title": title,
            "cover_url": "",
            "share_url": f"https://www.douyin.com/video/{aweme_id}",
            "create_time": create_time,
            "duration_ms": 1000,
            "is_top": False,
        })

    def _insert_video_snapshot(self, video_id, at: str, digg: int, comment: int = 0):
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute(
                "INSERT INTO snapshots (video_id, run_id, collected_at, digg_count, comment_count, "
                "share_count, collect_count, play_visible, source) VALUES (?,?,?,?,?,?,?,?,?)",
                (video_id, None, at, digg, comment, 0, 0, 1, "douyin_web"),
            )
            conn.commit()

    def test_follower_fallback_is_isolated_from_exact_trend(self):
        acc = self._account("粉丝口径")
        run1 = self.db.create_run("manual", 1)
        self.db.insert_account_snapshot(acc["id"], run1, {
            "follower_count": 1_000_000, "following_count": 10, "source": "douyin_web",
        })
        run2 = self.db.create_run("manual", 1)
        inserted = self.db.insert_account_snapshot(acc["id"], run2, {
            "follower_count": 1_500_000, "following_count": 10, "source": "iesdouyin_user_info",
        })
        self.assertIsNone(inserted)
        run3 = self.db.create_run("manual", 1)
        inserted = self.db.insert_account_snapshot(acc["id"], run3, {
            "follower_count": 1_020_000, "following_count": 10, "source": "iesdouyin_user_info",
        })
        self.assertIsNone(inserted)
        count = self.db.account_snapshots(acc["id"], limit=100)
        self.assertEqual(len(count), 1)

    def test_enabled_and_meta(self):
        acc = self._account("启停")
        self.assertEqual(acc["group_name"], "女明星")
        self.assertEqual(acc["tags"], "重点,待观察")
        self.assertTrue(self.db.set_account_enabled(acc["id"], False))
        self.assertFalse(self.db.get_account(acc["id"])["enabled"])
        self.assertTrue(self.db.update_account_meta(acc["id"], group_name="新剧", tags="观察中"))
        updated = self.db.get_account(acc["id"])
        self.assertEqual(updated["group_name"], "新剧")
        self.assertEqual(updated["tags"], "观察中")
        self.assertIn("新剧", self.db.groups())

    def test_rankings_and_reports(self):
        acc = self._account("排行")
        video = self._video(acc["id"], "1001", "爆款作品")
        now = datetime(2026, 11, 17, 12, 0, tzinfo=CST)
        self._insert_video_snapshot(video, (now - timedelta(hours=30)).isoformat(), 100)
        self._insert_video_snapshot(video, (now - timedelta(hours=24)).isoformat(), 120)
        self._insert_video_snapshot(video, (now - timedelta(hours=2)).isoformat(), 400)
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute(
                "INSERT INTO account_snapshots (account_id, run_id, collected_at, follower_count, "
                "following_count, source) VALUES (?,?,?,?,?,?)",
                (acc["id"], None, (now - timedelta(hours=25)).isoformat(), 1_000, 10, "douyin_web"),
            )
            conn.execute(
                "INSERT INTO account_snapshots (account_id, run_id, collected_at, follower_count, "
                "following_count, source) VALUES (?,?,?,?,?,?)",
                (acc["id"], None, (now - timedelta(hours=1)).isoformat(), 1_050, 10, "douyin_web"),
            )
            conn.commit()

        ranking = rankings.build(self.db, {"app_name": "test"}, hours=24, now=now)
        self.assertEqual(ranking["window_hours"], 24)
        self.assertEqual(ranking["videos"][0]["digg_count_delta"], 280)
        self.assertEqual(ranking["videos"][0]["account_name"], "排行")
        self.assertEqual(ranking["accounts"][0]["follower_delta"], 50)
        self.assertEqual(ranking["accounts"][0]["group_name"], "女明星")

        report = reports.build(self.db, {"app_name": "test"}, period="daily", now=now)
        self.assertEqual(report["period"], "daily")
        self.assertIn("# panel-metrics 日报", report["markdown"])
        self.assertIn("作品表现", report["markdown"])
        self.assertIn("爆款作品", report["markdown"])
        self.assertEqual(report["summary"]["interactions"], 280)

    def test_rankings_accept_one_hour_window(self):
        acc = self._account("短窗")
        video = self._video(acc["id"], "2001", "短窗作品")
        now = datetime(2026, 11, 17, 12, 0, tzinfo=CST)
        self._insert_video_snapshot(video, (now - timedelta(hours=13)).isoformat(), 80)
        self._insert_video_snapshot(video, (now - timedelta(hours=11)).isoformat(), 90)
        self._insert_video_snapshot(video, (now - timedelta(minutes=90)).isoformat(), 100)
        self._insert_video_snapshot(video, (now - timedelta(minutes=40)).isoformat(), 140)
        self._insert_video_snapshot(video, (now - timedelta(minutes=10)).isoformat(), 160)

        short = rankings.build(self.db, {"app_name": "test"}, hours=1, now=now)
        self.assertEqual(short["window_hours"], 1)
        self.assertEqual(short["videos"][0]["digg_count_delta"], 60)
        self.assertEqual(short["accounts"][0]["digg_delta"], 60)

    def test_retired_video_stats_stop_after_24h(self):
        acc = self._account("宽限")
        now = datetime(2026, 11, 17, 12, 0, tzinfo=CST)
        self._video(acc["id"], "3001", "新作", int((now - timedelta(hours=1)).timestamp()))
        self._video(acc["id"], "3002", "三号", int((now - timedelta(hours=48)).timestamp()))
        self._video(acc["id"], "3003", "二号", int((now - timedelta(hours=72)).timestamp()))
        old = self._video(acc["id"], "3004", "被挤出的旧作", int((now - timedelta(hours=96)).timestamp()))
        self._insert_video_snapshot(old, (now - timedelta(hours=30)).isoformat(), 50)
        self._insert_video_snapshot(old, (now - timedelta(hours=20)).isoformat(), 100)
        self._insert_video_snapshot(old, (now - timedelta(hours=2)).isoformat(), 300)

        fresh = rankings.build(self.db, {"top_n": 3, "video_stats_grace_hours": 24}, hours=24, now=now)
        self.assertEqual(fresh["stats_scope"], {"top_n": 3, "retired_grace_hours": 24})
        self.assertEqual([item["aweme_id"] for item in fresh["videos"]], ["3004"])
        self.assertEqual(fresh["videos"][0]["digg_count_delta"], 250)

        later = now + timedelta(hours=23)
        self._insert_video_snapshot(old, (later - timedelta(hours=26)).isoformat(), 100)
        self._insert_video_snapshot(old, (later - timedelta(hours=2)).isoformat(), 500)

        expired = rankings.build(self.db, {"top_n": 3, "video_stats_grace_hours": 24}, hours=24, now=later)
        self.assertFalse([item for item in expired["videos"] if item["aweme_id"] == "3004"])

        kept = rankings.build(self.db, {"top_n": 3, "video_stats_grace_hours": 25}, hours=24, now=later)
        self.assertEqual([item["aweme_id"] for item in kept["videos"]], ["3004"])
        self.assertEqual(kept["videos"][0]["digg_count_delta"], 200)

    def test_alert_dedupe_and_no_webhook_leak(self):
        cfg = {
            "alert_enabled": True,
            "alert_webhook": "https://example.com/secret-hook",
            "alert_min_severity": "warning",
            "alert_cooldown_minutes": 180,
            "alert_format": "generic",
        }
        anomalies = [{
            "id": "account:1:follower_drop",
            "type": "follower_drop",
            "severity": "warning",
            "title": "粉丝下降",
            "detail": "测试账号：-500",
        }]
        with mock.patch.object(alerts, "_post", return_value=(True, "")) as post:
            first = alerts.notify(self.db, cfg, anomalies)
            second = alerts.notify(self.db, cfg, anomalies)
        self.assertEqual(first["sent"], 1)
        self.assertEqual(second["sent"], 0)
        self.assertEqual(post.call_count, 1)
        self.assertNotIn("secret-hook", str(alerts.public_status(cfg)))
        with closing(sqlite3.connect(self.path)) as conn:
            rows = conn.execute("SELECT alert_key FROM alert_log").fetchall()
        self.assertEqual(len(rows), 1)

    def test_alert_test_message(self):
        cfg = {"alert_enabled": True, "alert_webhook": "https://example.com/hook",
               "alert_format": "feishu"}
        with mock.patch.object(alerts, "_post", return_value=(True, "")) as post:
            result = alerts.send_test(cfg)
        self.assertTrue(result["ok"])
        payload = post.call_args.args[1]
        self.assertEqual(payload["msg_type"], "text")


if __name__ == "__main__":
    unittest.main()

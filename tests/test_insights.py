import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from panel_metrics.db import Database
from panel_metrics.insights import build as build_insights
from panel_metrics.redact import redact

CST = timezone(timedelta(hours=8))


class InsightsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "monitor.db"
        self.db = Database(self.path)
        self.db.init()
        self.now = datetime(2026, 11, 17, 23, 30, tzinfo=CST)
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute(
                "INSERT INTO accounts (sec_uid,nickname,profile_url,enabled,created_at,last_collected_at,last_status,last_error) "
                "VALUES (?,?,?,?,?,?,?,?)",
                ("sec-a", "测试账号", "https://www.douyin.com/user/sec-a", 1,
                 "2026-11-17T00:00:00+08:00", "2026-11-17T22:30:00+08:00", "error", "模拟失败"),
            )
            conn.execute(
                "INSERT INTO videos (account_id,aweme_id,title,create_time,duration_ms,is_top,first_seen_at,last_seen_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (1, "aweme-1", "作品一", 1763300000, 1000, 0,
                 "2026-11-17T00:00:00+08:00", "2026-11-17T22:30:00+08:00"),
            )
            conn.execute(
                "INSERT INTO videos (account_id,aweme_id,title,create_time,duration_ms,is_top,first_seen_at,last_seen_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (1, "aweme-2", "作品二", 1763300001, 1000, 0,
                 "2026-11-17T00:00:00+08:00", "2026-11-17T22:30:00+08:00"),
            )
            # 作品一：01:30 +200，02:30 +400
            for t, digg, comment, share, collect in (
                ("2026-11-17T00:30:00+08:00", 100, 10, 1, 2),
                ("2026-11-17T01:30:00+08:00", 300, 30, 3, 4),
                ("2026-11-17T02:30:00+08:00", 700, 60, 6, 8),
            ):
                conn.execute(
                    "INSERT INTO snapshots (video_id,collected_at,digg_count,comment_count,share_count,collect_count) "
                    "VALUES (?,?,?,?,?,?)",
                    (1, t, digg, comment, share, collect),
                )
            # 作品二：02:30 +50，03:30 +20
            for t, digg, comment in (
                ("2026-11-17T01:30:00+08:00", 10, 1),
                ("2026-11-17T02:30:00+08:00", 60, 6),
                ("2026-11-17T03:30:00+08:00", 80, 8),
            ):
                conn.execute(
                    "INSERT INTO snapshots (video_id,collected_at,digg_count,comment_count,share_count,collect_count) "
                    "VALUES (?,?,?,?,?,?)",
                    (2, t, digg, comment, 0, 0),
                )
            # 粉丝净增：+1 万，-2 万
            for t, value in (
                ("2026-11-17T00:30:00+08:00", 1_000_000),
                ("2026-11-17T01:30:00+08:00", 1_010_000),
                ("2026-11-17T02:30:00+08:00", 990_000),
            ):
                conn.execute(
                    "INSERT INTO account_snapshots (account_id,collected_at,follower_count) VALUES (?,?,?)",
                    (1, t, value),
                )
            conn.execute(
                "INSERT INTO runs (started_at,finished_at,trigger,status,account_total,account_ok,account_failed,message) "
                "VALUES (?,?,?,?,?,?,?,?)",
                ("2026-11-17T02:20:00+08:00", "2026-11-17T02:30:00+08:00", "schedule", "partial", 1, 0, 1, "测试失败"),
            )
            conn.commit()

    def tearDown(self):
        self.tmp.cleanup()

    def test_timeline_sums_snapshot_deltas_by_hour(self):
        data = build_insights(self.db, {"interval_minutes": 30, "top_n": 3}, hours=24, now=self.now)
        timeline = data["timeline"]
        self.assertEqual(timeline["series"]["digg_delta"][1], 200)
        self.assertEqual(timeline["series"]["digg_delta"][2], 450)
        self.assertEqual(timeline["series"]["digg_delta"][3], 20)
        self.assertEqual(timeline["series"]["follower_delta"][1], 10_000)
        self.assertEqual(timeline["series"]["follower_delta"][2], -20_000)
        self.assertEqual(data["summary"]["digg_delta"], 670)
        self.assertEqual(data["summary"]["follower_delta"], -10_000)

    def test_timeline_includes_per_account_breakdown(self):
        data = build_insights(self.db, {"interval_minutes": 30, "top_n": 3}, hours=24, now=self.now)
        accounts = data["timeline"]["accounts"]
        self.assertEqual(len(accounts), 1)
        account = accounts[0]
        self.assertEqual(account["nickname"], "测试账号")
        self.assertEqual(account["series"]["digg_delta"][1], 200)
        self.assertEqual(account["series"]["digg_delta"][2], 450)
        self.assertEqual(account["series"]["follower_delta"][1], 10_000)
        self.assertEqual(account["totals"]["digg_delta"], 670)
        self.assertEqual(account["totals"]["comment_delta"], 57)
        self.assertEqual(account["totals"]["share_delta"], 5)
        self.assertEqual(account["totals"]["collect_delta"], 6)
        self.assertEqual(account["interactions"], 738)

    def test_one_hour_timeline_uses_current_hour_baseline(self):
        now = datetime(2026, 11, 17, 3, 30, tzinfo=CST)
        data = build_insights(self.db, {"interval_minutes": 30, "top_n": 3}, hours=1, now=now)
        timeline = data["timeline"]
        self.assertEqual(timeline["hours"], 1)
        self.assertEqual(len(timeline["labels"]), 1)
        # 03:30 的作品二快照以 02:30 为基线；作品一和粉丝在该小时窗口外。
        self.assertEqual(timeline["series"]["digg_delta"], [20])
        self.assertEqual(timeline["summary"]["digg_delta"], 20)

    def test_anomalies_detect_failure_drop_and_spike(self):
        data = build_insights(self.db, {"interval_minutes": 30, "top_n": 3}, hours=24, now=self.now)
        kinds = {item["type"] for item in data["anomalies"]}
        self.assertIn("collect_failed", kinds)
        self.assertIn("run_partial", kinds)
        self.assertIn("follower_drop", kinds)
        # 作品一还没有足够历史，不应误报突增；只验证已经有回退/失败类。
        self.assertGreaterEqual(data["summary"]["anomaly_total"], 3)

    def test_global_collection_gap_is_reported_once(self):
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute(
                "UPDATE accounts SET last_status='ok', last_error='', "
                "last_collected_at='2026-11-17T10:00:00+08:00'"
            )
            conn.execute(
                "UPDATE runs SET status='ok', finished_at='2026-11-17T10:00:00+08:00'"
            )
            conn.commit()
        data = build_insights(self.db, {"interval_minutes": 30, "top_n": 3}, hours=24, now=self.now)
        kinds = {item["type"] for item in data["anomalies"]}
        self.assertIn("run_gap", kinds)
        self.assertNotIn("collect_gap", kinds)
        run_gap = next(item for item in data["anomalies"] if item["type"] == "run_gap")
        self.assertEqual(run_gap["affected_accounts"], 1)

    def test_redact_hides_token_and_cookie_values(self):
        token = "github_pat_" + "b" * 30
        text = f"failed {token}; sessionid=abc123 passport_csrf_token=def456"
        safe = redact(text)
        self.assertNotIn(token, safe)
        self.assertNotIn("abc123", safe)
        self.assertNotIn("def456", safe)
        self.assertIn("<已隐藏-令牌>", safe)
        self.assertIn("sessionid=<已隐藏>", safe)


if __name__ == "__main__":
    unittest.main()

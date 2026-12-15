#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""手机端 JSON 导出测试（schema 2：核心快照 + 按需趋势文件）。"""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from panel_metrics import config
from panel_metrics.db import Database
from tools import export_mobile_state


CST = timezone(timedelta(hours=8))


class MobileExportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "mobile.db"
        self.cookie = Path(self.tmp.name) / "cookie.txt"
        self.cookie.write_text("sessionid=test; uid=1", encoding="utf-8")
        self.db = Database(self.path)
        self.db.init()
        self.cfg = dict(config.DEFAULTS)
        self.cfg["db_path"] = str(self.path)
        self.cfg["cookie_file"] = str(self.cookie)
        self.cfg["alert_webhook"] = "test-webhook-must-not-leak"
        self.account = self.db.upsert_account(
            "MS4wLjABAAAA_mobile", "https://www.douyin.com/user/mobile", "手机账号",
            group_name="女明星",
        )
        self.video = self.db.upsert_video(self.account["id"], {
            "aweme_id": "9001",
            "title": "测试作品",
            "cover_url": "",
            "share_url": "https://www.douyin.com/video/9001",
            "create_time": 100,
            "duration_ms": 1000,
            "is_top": False,
        })
        now = datetime(2026, 11, 19, 12, 0, tzinfo=CST)
        run = self.db.create_run("manual", 1)
        self.db.insert_snapshot(self.video, run, {
            "digg_count": 100,
            "comment_count": 10,
            "share_count": 2,
            "collect_count": 3,
            "play_visible": 1,
        })
        self.db.insert_account_snapshot(self.account["id"], run, {
            "follower_count": 100, "following_count": 5, "source": "douyin_web",
        })

    def tearDown(self):
        self.tmp.cleanup()

    def test_bundle_contains_mobile_routes(self):
        core, followers, snapshots, video_files = export_mobile_state.bundle(self.db, self.cfg)
        self.assertEqual(core["schema"], 2)
        self.assertEqual(len(core["overview"]["accounts"]), 1)
        # 核心 JSON 只保留首屏；趋势和全量作品改为按需文件。
        self.assertEqual(core["snapshots"], {})
        self.assertEqual(core["followers"], {})
        self.assertIn("1", core["insights"])
        self.assertIn("24", core["insights"])
        self.assertIn("1", core["compare"])
        self.assertIn("12", core["compare"])
        self.assertIn("24", core["compare"])
        self.assertIn("168", core["compare"])
        self.assertIn("daily", core["reports"])
        self.assertIn("weekly", core["reports"])
        for window in core["compare"].values():
            self.assertNotIn("videos", window)
        self.assertNotIn("github_config", core)
        self.assertNotIn("alerts_config", core)
        overview = core["overview"]
        for key in ("alerts", "runs", "logs"):
            self.assertNotIn(key, overview)
        self.assertIn("health", overview)
        self.assertIn("highlights", core)
        self.assertFalse(overview["config"]["collect_enabled"])
        self.assertFalse(overview["config"]["scheduler_enabled"])
        # 按需趋势文件内容可独立使用。
        self.assertEqual(list(followers), [str(self.account["id"])])
        self.assertEqual(list(snapshots), ["9001"])
        self.assertEqual(list(video_files), [str(self.account["id"])])
        self.assertNotIn("all_videos", overview["accounts"][0])
        self.assertEqual(overview["accounts"][0]["all_videos_count"], 1)
        serialized = json.dumps(core)
        self.assertNotIn("test-webhook-must-not-leak", serialized)
        self.assertNotIn("sessionid=test", serialized)

    def test_bundle_exposes_all_account_videos_for_drilldown(self):
        for index in range(2, 5):
            self.db.upsert_video(self.account["id"], {
                "aweme_id": f"900{index}",
                "title": f"测试作品 {index}",
                "cover_url": "",
                "share_url": f"https://www.douyin.com/video/900{index}",
                "create_time": 100 + index,
                "duration_ms": 1000,
                "is_top": False,
            })
        core, _, _, video_files = export_mobile_state.bundle(self.db, self.cfg)
        account = core["overview"]["accounts"][0]
        self.assertEqual(len(account["videos"]), 3)
        self.assertEqual(account["all_videos_count"], 4)
        videos = video_files[str(self.account["id"])]["videos"]
        self.assertEqual(len(videos), 4)
        self.assertEqual(
            {video["aweme_id"] for video in videos},
            {"9001", "9002", "9003", "9004"},
        )

    def test_write_payload_reuses_unchanged_trends_and_removes_stale_files(self):
        out = Path(self.tmp.name) / "mobile.json"
        # 固定生成时间，保证两次导出内容一致时文件不被重写。
        frozen = datetime(2026, 11, 19, 12, 0, 0, tzinfo=CST)
        with mock.patch("panel_metrics.timeutil.now", return_value=frozen):
            export_mobile_state.write_payload(self.path, self.cfg, out)
            follower_file = Path(self.tmp.name) / "mobile-followers" / f"{self.account['id']}.json"
            snapshot_file = Path(self.tmp.name) / "mobile-snapshots" / "9001.json"
            video_file = Path(self.tmp.name) / "mobile-videos" / f"{self.account['id']}.json"
            follower_mtime = follower_file.stat().st_mtime_ns
            snapshot_mtime = snapshot_file.stat().st_mtime_ns
            video_mtime = video_file.stat().st_mtime_ns
            stale_follower = follower_file.with_name("999.json")
            stale_snapshot = snapshot_file.with_name("stale.json")
            stale_video = video_file.with_name("999.json")
            stale_follower.write_text("{}", encoding="utf-8")
            stale_snapshot.write_text("{}", encoding="utf-8")
            stale_video.write_text("{}", encoding="utf-8")

            export_mobile_state.write_payload(self.path, self.cfg, out)
        self.assertEqual(follower_file.stat().st_mtime_ns, follower_mtime)
        self.assertEqual(snapshot_file.stat().st_mtime_ns, snapshot_mtime)
        self.assertEqual(video_file.stat().st_mtime_ns, video_mtime)
        self.assertFalse(stale_follower.exists())
        self.assertFalse(stale_snapshot.exists())
        self.assertFalse(stale_video.exists())

    def test_write_payload_splits_trend_files(self):
        out = Path(self.tmp.name) / "mobile.json"
        stats = export_mobile_state.write_payload(self.path, self.cfg, out)
        self.assertTrue(out.is_file())
        self.assertEqual(stats["snapshot_files"], 1)
        self.assertEqual(stats["follower_files"], 1)
        self.assertEqual(stats["video_files"], 1)
        snapshot_file = Path(self.tmp.name) / "mobile-snapshots" / "9001.json"
        follower_file = Path(self.tmp.name) / "mobile-followers" / f"{self.account['id']}.json"
        video_file = Path(self.tmp.name) / "mobile-videos" / f"{self.account['id']}.json"
        self.assertTrue(snapshot_file.is_file())
        self.assertTrue(follower_file.is_file())
        self.assertTrue(video_file.is_file())
        snapshot_payload = json.loads(snapshot_file.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(snapshot_payload["snapshots"]), 1)
        self.assertIn("generated_at", snapshot_payload)
        follower_payload = json.loads(follower_file.read_text(encoding="utf-8"))
        self.assertIn("generated_at", follower_payload)
        video_payload = json.loads(video_file.read_text(encoding="utf-8"))
        self.assertEqual(video_payload["total"], 1)
        self.assertEqual(video_payload["videos"][0]["aweme_id"], "9001")


if __name__ == "__main__":
    unittest.main()

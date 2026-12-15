import csv
import io
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from panel_metrics import config
from panel_metrics.db import Database
from panel_metrics.hooks import github
from panel_metrics.jobs.manager import CollectionManager
from panel_metrics.server import staticfiles as static
from panel_metrics.server.app import create_handler


class TransportContractTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db_path = Path(self.temp.name) / "server.db"
        self.site = Path(self.temp.name) / "site"
        (self.site / "assets").mkdir(parents=True)
        (self.site / "index.html").write_text('<div id="app"></div>', encoding="utf-8")
        (self.site / "assets" / "app.js").write_text('console.log("app")', encoding="utf-8")
        (self.site / "sw.js").write_text("self.skipWaiting()", encoding="utf-8")
        self.static_paths = mock.patch.object(static, "STATIC_DIR", self.site)
        self.static_paths.start()
        self.addCleanup(self.static_paths.stop)
        self.db = Database(self.db_path)
        self.db.init()
        account = self.db.upsert_account(
            "7001", "https://v.douyin.com/example/", "测试账号"
        )
        account_id = account["id"]
        self.db.upsert_video(account_id, {
            "aweme_id": "9001",
            "title": "测试视频",
            "cover_url": "https://example.invalid/cover.jpg",
            "create_time": 1700000000,
        })
        run_id = self.db.create_run("test", 1)
        self.db.finish_run(run_id, "ok", 1, 0)
        self.db.insert_account_snapshot(
            account_id, run_id,
            {"follower_count": 123, "following_count": 10, "source": "douyin_web"},
        )
        videos = self.db.videos(account_id)
        self.db.insert_snapshot(
            videos[0]["id"], run_id,
            {"digg_count": 10, "comment_count": 2, "share_count": 3, "play_count": 100},
        )
        self.config = dict(config.DEFAULTS)
        self.config["alert_webhook"] = "test-webhook-must-not-leak"
        self.config["cookie_file"] = str(Path(self.temp.name) / "missing-cookie.txt")
        manager = CollectionManager(self.config, self.db)
        self.server = ThreadingHTTPServer(
            ("127.0.0.1", 0), create_handler(manager, self.db, self.config)
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._stop_server)

    def _stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    def _request(self, path, method="GET", payload=None, raw_body=None):
        body = raw_body
        headers = {}
        if payload is not None:
            body = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = Request(
            f"http://127.0.0.1:{self.server.server_port}{path}",
            data=body,
            headers=headers,
            method=method,
        )
        try:
            with urlopen(request, timeout=3) as response:
                return response.status, response.headers.get_content_type(), response.read()
        except HTTPError as error:
            return error.code, error.headers.get_content_type(), error.read()

    def _json(self, path, method="GET", payload=None):
        status, content_type, body = self._request(path, method, payload)
        self.assertEqual(content_type, "application/json")
        return status, json.loads(body.decode("utf-8"))

    def test_cloud_single_write_blocks_account_set_mutation(self):
        self.config["collect_enabled"] = False
        account_id = self.db.list_accounts()[0]["id"]
        status, body = self._json(f"/api/accounts/{account_id}", method="DELETE")
        self.assertEqual(status, 409)
        self.assertIn("账号集合只读", body["error"])
        status, body = self._json(
            "/api/accounts", method="POST",
            payload={"input": "https://www.douyin.com/user/new-account"},
        )
        self.assertEqual(status, 409)
        self.assertIn("账号集合只读", body["error"])
        self.assertEqual(len(self.db.list_accounts()), 1)

    def test_health_state_and_export_contracts(self):
        status, body = self._json("/api/system")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(
            set(body["data"]), {"now", "user_agent", "chrome_version", "profile_fallback"}
        )

        patches = [
            mock.patch.object(config, "cookie_summary", return_value={"configured": False, "length": 0}),
            mock.patch.object(github, "pat_status", return_value={"configured": False, "source": "none"}),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        status, body = self._json("/api/overview")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        state = body["data"]
        for key in ("config", "cookie", "github", "collector", "stats", "groups", "accounts", "health"):
            self.assertIn(key, state)
        for key in ("alerts", "runs", "logs"):
            self.assertNotIn(key, state)
        self.assertNotIn("alert_webhook", state)
        self.assertNotIn("test-webhook-must-not-leak", json.dumps(state))

        status, body = self._json("/api/compare?hours=24")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertIn("accounts", body["data"])
        self.assertNotIn("videos", body["data"])

        status, body = self._json("/api/insights?hours=1")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["data"]["timeline"]["hours"], 1)

        status, content_type, body = self._request("/api/export.csv")
        self.assertEqual(status, 200)
        self.assertEqual(content_type, "text/csv")
        rows = list(csv.reader(io.StringIO(body.decode("utf-8-sig"))))
        self.assertEqual(rows[0][:5], ["账号", "sec_uid", "粉丝数", "粉丝采集时间", "视频ID"])
        self.assertTrue(any(row[0] == "测试账号" for row in rows[1:]))

    def test_static_shell_assets_and_path_boundaries(self):
        status, content_type, body = self._request("/")
        self.assertEqual(status, 200)
        self.assertEqual(content_type, "text/html")
        self.assertIn(b'id="app"', body)

        status, content_type, body = self._request("/runtime-config.js")
        self.assertEqual(status, 200)
        self.assertEqual(content_type, "application/javascript")
        self.assertIn(b"PANEL_MODE = 'live'", body)

        status, content_type, body = self._request("/assets/app.js")
        self.assertEqual(status, 200)
        self.assertEqual(content_type, "application/javascript")
        self.assertIn(b"console.log", body)

        status, _, body = self._request("/sw.js")
        self.assertEqual(status, 200)
        self.assertIn(b"skipWaiting", body)
        self.assertEqual(self._request("/web/app.js")[0], 404)
        self.assertEqual(self._request("/assets/../cookie.txt")[0], 404)
        self.assertIsNone(static.read_static("../cookie.txt"))

    def test_xhs_account_note_and_export_contracts(self):
        user_id = "5f1c2a3b4c5d6e7f8091a2b3"
        status, body = self._json(
            "/api/xhs/accounts", method="POST",
            payload={"input": f"https://www.xiaohongshu.com/user/profile/{user_id}"},
        )
        self.assertEqual(status, 201)
        account_id = body["data"]["account"]["id"]
        self.assertEqual(body["data"]["account"]["user_id"], user_id)
        note_id = "7c2d4e6f8a9b0c1d2e3f4a5e"
        self.db.upsert_xhs_note({
            "note_id": note_id,
            "account_id": account_id,
            "title": "露营笔记",
            "content": "正文",
            "author_id": user_id,
            "author_name": "作者",
            "create_time": 1700000000,
            "note_type": "normal",
            "share_url": f"https://www.xiaohongshu.com/explore/{note_id}",
            "image_urls": ["https://example.invalid/1.jpg"],
            "tags": ["露营"],
        })
        run_id = self.db.create_run("test", 1, platform="xhs")
        self.db.insert_xhs_note_snapshot(note_id, run_id, {
            "liked_count": 10, "collected_count": 2,
            "comment_count": 3, "share_count": 1,
        })
        self.db.insert_xhs_account_snapshot(account_id, run_id, {
            "follower_count": 109, "following_count": 271,
            "liked_count": 1217, "collected_count": 378,
            "liked_collected_count": 1595, "posted_count": 52,
        })
        self.db.finish_run(run_id, "ok", 1, 0)

        status, body = self._json("/api/xhs/accounts")
        self.assertEqual(status, 200)
        self.assertEqual(body["data"]["accounts"][0]["note_count"], 1)
        self.assertEqual(body["data"]["stats"]["notes"], 1)
        self.assertEqual(body["data"]["stats"]["accounts"], 1)

        status, body = self._json(f"/api/xhs/accounts/{account_id}/notes")
        self.assertEqual(status, 200)
        self.assertEqual(body["data"]["notes"][0]["latest"]["liked_count"], 10)
        self.assertEqual(body["data"]["notes"][0]["image_urls"], ["https://example.invalid/1.jpg"])

        status, body = self._json(f"/api/xhs/accounts/{account_id}/snapshots")
        self.assertEqual(status, 200)
        self.assertEqual(body["data"]["snapshots"][0]["follower_count"], 109)

        status, body = self._json(f"/api/xhs/notes/{note_id}/snapshots")
        self.assertEqual(status, 200)
        self.assertEqual(body["data"]["snapshots"][0]["liked_count"], 10)

        status, content_type, raw = self._request(f"/api/xhs/export.csv?account_id={account_id}")
        self.assertEqual(status, 200)
        self.assertEqual(content_type, "text/csv")
        rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
        self.assertEqual(rows[0][:4], ["笔记ID", "标题", "作者", "发布时间"])
        self.assertEqual(rows[1][0], note_id)

        status, body = self._json(
            f"/api/xhs/accounts/{account_id}", method="PATCH",
            payload={"enabled": False},
        )
        self.assertEqual(status, 200)
        self.assertFalse(body["data"]["enabled"])

        status, body = self._json(f"/api/xhs/accounts/{account_id}", method="DELETE")
        self.assertEqual(status, 200)
        self.assertTrue(body["data"]["deleted"])
        self.assertEqual(self.db.list_xhs_accounts(), [])
        self.assertEqual(self.db.xhs_notes(), [])

    def test_snapshot_routes_and_account_update(self):
        account = self.db.list_accounts()[0]
        status, body = self._json(f"/api/accounts/{account['id']}/followers")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        followers = body["data"]
        self.assertEqual(followers["account"]["nickname"], "测试账号")
        self.assertEqual(followers["snapshots"][0]["follower_count"], 123)
        self.assertIsInstance(followers["downsampled"], bool)

        video = self.db.videos(account["id"])[0]
        status, body = self._json(f"/api/accounts/{account['id']}/videos")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["data"]["total"], 1)
        self.assertEqual(body["data"]["videos"][0]["aweme_id"], video["aweme_id"])

        status, body = self._json(f"/api/videos/{video['aweme_id']}/snapshots")
        self.assertEqual(status, 200)
        snapshots = body["data"]
        self.assertEqual(snapshots["snapshots"][0]["digg_count"], 10)
        self.assertEqual(snapshots["snapshots"][0]["play_count"], 100)

        status, body = self._json(
            f"/api/accounts/{account['id']}", "PATCH", {"group_name": "新分组", "tags": "标签"}
        )
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertTrue(body["data"]["updated"])
        self.assertEqual(self.db.list_accounts()[0]["group_name"], "新分组")
        self.assertEqual(self.db.list_accounts()[0]["tags"], "标签")

    def test_error_boundaries_keep_json_shape(self):
        status, body = self._json("/api/not-found")
        self.assertEqual(status, 404)
        self.assertEqual(body, {"ok": False, "error": "接口不存在"})

        status, _, raw = self._request("/api/jobs/collect", "POST", raw_body=b"{bad json")
        self.assertEqual(status, 400)
        self.assertFalse(json.loads(raw)["ok"])
        self.assertTrue(json.loads(raw)["error"])

        status, body = self._json("/api/accounts/999999", "DELETE")
        self.assertEqual(status, 404)
        self.assertEqual(body, {"ok": True, "data": {"deleted": False}})


if __name__ == "__main__":
    unittest.main()

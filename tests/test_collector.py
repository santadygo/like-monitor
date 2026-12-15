#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""采集字段解析测试（除本地短链桩外不访问网络）。"""
import base64
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from panel_metrics.collect.browser import _profile_is_locked, parse_cookie, write_cookie_file
from panel_metrics.collect.errors import CollectorError, RiskControlError
from panel_metrics.collect.inputs import resolve_account_input
from panel_metrics.collect.parsing import (
    capture_matches,
    candidates_from_payloads,
    extract_aweme,
    header_value,
    parse_profile_payload,
    pick_response,
    risk_from_headers,
    videos_from_capture,
)
from panel_metrics.config import chrome_ua

SEC = "MS4wLjABAAAApb9Ie-MmEuvQNZS_-jVblQxrrC4hjR8nvP3tafBpbUV9KTYfs-c63AzBxZTQ4rNd"


class _ShortLinkHandler(BaseHTTPRequestHandler):
    hits = []

    def do_GET(self):
        type(self).hits.append(self.path)
        if self.path == "/short":
            self.send_response(302)
            self.send_header("Location", f"/user/{SEC}")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, fmt, *args):
        pass


def make_aweme(aid, create, digg, sec="MS4wLjABAAAA_target", top=False):
    return {
        "aweme_id": aid,
        "desc": f"标题 {aid}",
        "create_time": create,
        "is_top": top,
        "author": {
            "sec_uid": sec,
            "uid": "123",
            "nickname": "作者",
            "avatar_thumb": {"url_list": ["https://cdn.example.com/a.jpg"]},
        },
        "video": {
            "duration": 12300,
            "cover": {"url_list": ["https://cdn.example.com/cover.jpg"]},
        },
        "statistics": {
            "play_count": 0,
            "digg_count": digg,
            "comment_count": 3,
            "share_count": 4,
            "collect_count": 5,
        },
    }


class CollectorParseTest(unittest.TestCase):
    def test_parse_profile_payload_matches_target(self):
        payload = {
            "status_code": 0,
            "user": {
                "sec_uid": SEC,
                "nickname": "目标账号",
                "follower_count": 33625542,
                "following_count": 89,
            },
        }
        info = parse_profile_payload(payload, SEC)
        self.assertEqual(info["follower_count"], 33625542)
        self.assertEqual(info["following_count"], 89)
        self.assertEqual(info["nickname"], "目标账号")
        self.assertEqual(
            parse_profile_payload(payload, "MS4wLjABAAAA_other"),
            {},
        )

    def test_extract_fields(self):
        v = extract_aweme(make_aweme("1", 100, 10))
        self.assertEqual(v["title"], "标题 1")
        self.assertEqual(v["duration_ms"], 12300)
        self.assertEqual(v["stats"]["digg_count"], 10)
        self.assertEqual(v["stats"]["comment_count"], 3)
        self.assertEqual(v["stats"]["share_count"], 4)
        self.assertEqual(v["stats"]["collect_count"], 5)
        self.assertFalse(v["stats"]["play_visible"])
        self.assertEqual(v["author"]["nickname"], "作者")
        self.assertEqual(v["share_url"], "https://www.douyin.com/video/1")

    def test_sort_desc_and_top_n(self):
        items = [
            make_aweme("pinned", 100, 50, top=True),
            make_aweme("new", 400, 1),
            make_aweme("mid", 300, 2),
            make_aweme("old", 200, 3),
        ]
        videos, author = videos_from_capture({"items": items}, "MS4wLjABAAAA_target", top_n=3)
        self.assertEqual([v["aweme_id"] for v in videos], ["new", "mid", "old"])
        self.assertEqual(author["nickname"], "作者")

    def test_known_old_video_keeps_collecting_during_grace(self):
        items = [
            make_aweme("new", 1000, 1),
            make_aweme("mid", 900, 2),
            make_aweme("old", 800, 3),
            make_aweme("older", 700, 4),
            make_aweme("unknown", 600, 5),
        ]
        videos, _ = videos_from_capture(
            {"items": items},
            "MS4wLjABAAAA_target",
            top_n=3,
            known_ids={"older"},
            grace_hours=24,
            now=1000,
        )
        self.assertEqual([v["aweme_id"] for v in videos], ["new", "mid", "old", "older"])
        expired, _ = videos_from_capture(
            {"items": items},
            "MS4wLjABAAAA_target",
            top_n=3,
            known_ids={"older"},
            grace_hours=24,
            now=1000 + 25 * 3600,
        )
        self.assertEqual([v["aweme_id"] for v in expired], ["new", "mid", "old"])

    def test_pick_response_matches_sec_uid(self):
        target = "MS4wLjABAAAA_target"
        captured = [
            {"url": "https://www.douyin.com/aweme/v1/web/aweme/post/?sec_user_id=other",
             "items": [make_aweme("x", 1, 1, sec="MS4wLjABAAAA_other")]},
            {"url": f"https://www.douyin.com/aweme/v1/web/aweme/post/?sec_user_id={target}",
             "items": [make_aweme("y", 2, 2)]},
        ]
        self.assertEqual(pick_response(captured, target)["items"][0]["aweme_id"], "y")

    def test_pick_response_prefers_larger_target_list(self):
        target = "MS4wLjABAAAA_target"
        small = {"url": f"https://www.douyin.com/aweme/v1/web/aweme/post/?sec_user_id={target}",
                 "items": [make_aweme("s", 1, 1)]}
        big = {"url": f"https://www.douyin.com/aweme/v1/web/aweme/post/?sec_user_id={target}",
               "items": [make_aweme(str(i), i + 1, 1) for i in range(20)]}
        selected = pick_response([small, big], target)
        self.assertEqual(len(selected["items"]), 20)
        self.assertEqual(selected["items"][0]["aweme_id"], "0")

    def test_search_candidate_parse_and_dedupe(self):
        user = {
            "sec_uid": "MS4wLjABAAAA_search",
            "nickname": "小柯基",
            "unique_id": "53532468346",
            "follower_count": 95256,
            "signature": "签名",
            "avatar_thumb": {"url_list": ["https://cdn.example.com/avatar.jpg"]},
        }
        payload = {
            "user_list": [
                {"user_info": user},
                {"user_info": dict(user)},  # 同一个账号重复出现
                {"user_info": {"nickname": "没有 sec_uid"}},
                {"user_info": {**user, "sec_uid": "MS4wLjABAAAA_other", "nickname": "另一个"}},
            ]
        }
        candidates = candidates_from_payloads([payload], "小柯基", 10)
        self.assertEqual(len(candidates), 2)
        self.assertEqual(candidates[0]["nickname"], "小柯基")
        self.assertEqual(candidates[0]["unique_id"], "53532468346")
        self.assertEqual(candidates[0]["follower_count"], 95256)
        self.assertEqual(candidates[0]["avatar_url"], "https://cdn.example.com/avatar.jpg")
        self.assertTrue(candidates[0]["profile_url"].endswith("MS4wLjABAAAA_search"))

    def test_search_candidates_merge_multiple_payloads(self):
        first = {"user_list": [{"user_info": {
            "sec_uid": "MS4wLjABAAAA_one", "nickname": "一号",
        }}]}
        second = {"user_list": [
            {"user_info": {"sec_uid": "MS4wLjABAAAA_one", "nickname": "一号"}},
            {"user_info": {"sec_uid": "MS4wLjABAAAA_two", "nickname": "二号"}},
        ]}
        candidates = candidates_from_payloads([first, second], "小柯基", 10)
        self.assertEqual([c["nickname"] for c in candidates], ["一号", "二号"])

    def test_capture_matches(self):
        target = "MS4wLjABAAAA_target"
        wrong = {
            "url": "https://www.douyin.com/aweme/v1/web/aweme/post/?sec_user_id=other",
            "items": [make_aweme("x", 1, 1, sec="MS4wLjABAAAA_other")],
        }
        by_url = {
            "url": f"https://www.douyin.com/aweme/v1/web/aweme/post/?sec_user_id={target}",
            "items": [],
        }
        by_author = {"url": "https://www.douyin.com/aweme/v1/web/aweme/post/",
                     "items": [make_aweme("y", 2, 2)]}
        wrong_tab = {
            "url": f"https://www.douyin.com/aweme/v1/web/aweme/post/?sec_user_id={target}",
            "items": [make_aweme("z", 3, 3, sec="MS4wLjABAAAA_other")],
        }
        self.assertFalse(capture_matches(wrong, target))
        self.assertTrue(capture_matches(by_url, target))
        self.assertTrue(capture_matches(by_author, target))
        # URL 是目标账号，但条目属于别人（喜欢/收藏 tab），不能算命中。
        self.assertFalse(capture_matches(wrong_tab, target))

    def test_short_link_only_reads_location(self):
        _ShortLinkHandler.hits = []
        srv = HTTPServer(("127.0.0.1", 0), _ShortLinkHandler)
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            sec, url = resolve_account_input(
                f"http://127.0.0.1:{srv.server_address[1]}/short"
            )
            self.assertEqual(sec, SEC)
            self.assertTrue(url.endswith(SEC))
            # 只请求短链第一跳，不能跟随到 /user/... 落地页。
            self.assertEqual(_ShortLinkHandler.hits, ["/short"])
        finally:
            srv.shutdown()
            srv.server_close()
            thread.join(timeout=1)

    def test_wrong_author_does_not_fall_back(self):
        videos, author = videos_from_capture(
            {"items": [make_aweme("x", 1, 1, sec="MS4wLjABAAAA_other")]},
            "MS4wLjABAAAA_target",
        )
        self.assertEqual(videos, [])
        self.assertEqual(author, {})

    def test_resolve_sec_uid(self):
        sec = "MS4wLjABAAAApb9Ie-MmEuvQNZS_-jVblQxrrC4hjR8nvP3tafBpbUV9KTYfs-c63AzBxZTQ4rNd"
        parsed, url = resolve_account_input(f"https://www.douyin.com/user/{sec}?from_tab_name=main")
        self.assertEqual(parsed, sec)
        self.assertTrue(url.endswith(sec))
        parsed2, url2 = resolve_account_input(sec)
        self.assertEqual(parsed2, sec)
        self.assertTrue(url2.endswith(sec))

    def test_cookie_parse(self):
        cookies = parse_cookie("a=1; b=2=3; bad; c=")
        self.assertEqual([c["name"] for c in cookies], ["a", "b", "c"])
        self.assertEqual(cookies[1]["value"], "2=3")

    def test_header_lookup_is_case_insensitive(self):
        headers = {"X-Tt-Logid": "20261117ABCDEF", "x-vc-bdturing-parameters": "abc"}
        self.assertEqual(header_value(headers, "x-tt-logid"), "20261117ABCDEF")
        self.assertEqual(header_value(headers, "X-VC-BDTURING-PARAMETERS"), "abc")
        self.assertEqual(header_value(headers, "missing"), "")

    def test_risk_from_bdturing_header(self):
        payload = {"subtype": "slide", "scene": "search"}
        value = base64.b64encode(json.dumps(payload).encode()).decode()
        info = risk_from_headers({
            "X-Vc-Bdturing-Parameters": value,
            "X-Tt-Logid": "log-1",
        })
        self.assertEqual(info, {"kind": "bdturing", "detail": "slide", "logid": "log-1"})

    def test_risk_from_passport_header(self):
        value = json.dumps({"event_params": {"verify_scene": "profile"}})
        info = risk_from_headers({
            "x-tt-verify-passport-decision": value,
            "x-tt-logid": "log-2",
        })
        self.assertEqual(info, {"kind": "passport", "detail": "profile", "logid": "log-2"})
        self.assertIsNone(risk_from_headers({"x-tt-logid": "log-2"}))

    def test_profile_lock_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp)
            self.assertFalse(_profile_is_locked(profile))
            (profile / "SingletonLock").write_text("", encoding="utf-8")
            self.assertTrue(_profile_is_locked(profile))
            (profile / "SingletonLock").unlink()
            self.assertFalse(_profile_is_locked(profile))

    def test_write_cookie_file_requires_session(self):
        class FakeContext:
            def __init__(self, cookies):
                self._cookies = cookies

            def cookies(self, url):
                return list(self._cookies)

        cookies = [
            {"name": "sessionid", "value": "s1", "domain": ".douyin.com"},
            {"name": "ttwid", "value": "t1", "domain": ".douyin.com"},
            {"name": "other", "value": "x", "domain": ".example.com"},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cookie.txt"
            ok = write_cookie_file(
                FakeContext(cookies), {"cookie_file": str(path)}, log=lambda m: None
            )
            self.assertTrue(ok)
            self.assertEqual(path.read_text(encoding="utf-8"), "sessionid=s1; ttwid=t1")

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cookie.txt"
            ok = write_cookie_file(
                FakeContext([{"name": "ttwid", "value": "t1", "domain": ".douyin.com"}]),
                {"cookie_file": str(path)},
                log=lambda m: None,
            )
            self.assertFalse(ok)
            self.assertFalse(path.exists())

    def test_risk_error_is_not_retryable(self):
        self.assertTrue(CollectorError("network").retryable)
        self.assertFalse(CollectorError("cookie", retryable=False).retryable)
        err = RiskControlError("bdturing", "slide", "log-1")
        self.assertFalse(err.retryable)
        self.assertIn("bdturing", str(err))
        self.assertIn("log-1", str(err))

    def test_chrome_ua_uses_real_major_version(self):
        ua = chrome_ua("157.0.8103.51")
        self.assertIn("Chrome/157.0.0.0", ua)
        self.assertNotIn("Chrome/143", ua)


if __name__ == "__main__":
    unittest.main()

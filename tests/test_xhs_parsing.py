#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""小红书解析与 Cookie 兼容测试。"""
import unittest
from unittest import mock

from panel_metrics.collect import xhs_parsing as parsing
from panel_metrics.collect import xhs_profile
from panel_metrics.collect.errors import InputError
from panel_metrics.collect.xhs import XhsClient, parse_cookie


NOTE_ID = "7c2d4e6f8a9b0c1d2e3f4a5e"


class XhsParsingTest(unittest.TestCase):
    def test_parse_count(self):
        self.assertEqual(parsing.parse_count("1.2万"), 12000)
        self.assertEqual(parsing.parse_count("3,082"), 3082)
        self.assertEqual(parsing.parse_count("10万+"), 100000)
        self.assertEqual(parsing.parse_count("1.6K"), 1600)
        self.assertEqual(parsing.parse_count(""), 0)
        self.assertEqual(parsing.parse_count(None), 0)

    def test_profile_state_parses_account_and_notes(self):
        state = {
            "user": {
                "userPageData": {
                    "basicInfo": {
                        "nickname": "Z宅哥哥",
                        "imageb": "https://a/avatar.jpg",
                        "redId": "zhaigege001",
                        "ipLocation": "福建",
                        "desc": "简介",
                    },
                    "interactions": [
                        {"type": "follows", "name": "关注", "count": "271"},
                        {"type": "fans", "name": "粉丝", "count": "109"},
                        {"type": "interaction", "name": "获赞与收藏", "count": "1.6K"},
                    ],
                    "posted": 52,
                    "liked": 1217,
                    "collected": 378,
                },
                "notes": [[{
                    "id": NOTE_ID,
                    "xsecToken": "token-9",
                    "noteCard": {
                        "displayTitle": "数一数有几只猫",
                        "type": "normal",
                        "time": 1795774954000,
                        "user": {"userId": "u1", "nickName": "Z宅哥哥"},
                        "interactInfo": {"likedCount": "3"},
                        "cover": {"infoList": [{"url": "https://a/cover.jpg"}]},
                    },
                }]],
            },
        }
        profile, notes = xhs_profile.parse_profile_state(state, "u1")
        self.assertEqual(profile["nickname"], "Z宅哥哥")
        self.assertEqual(profile["red_id"], "zhaigege001")
        self.assertEqual(profile["follower_count"], 109)
        self.assertEqual(profile["following_count"], 271)
        self.assertEqual(profile["liked_collected_count"], 1600)
        self.assertEqual(profile["posted_count"], 52)
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["note_id"], NOTE_ID)
        self.assertEqual(notes[0]["title"], "数一数有几只猫")
        self.assertEqual(notes[0]["create_time"], 1795774954)
        self.assertEqual(notes[0]["cover_url"], "https://a/cover.jpg")
        self.assertIn("xsec_token=token-9", notes[0]["share_url"])

    def test_client_rejects_blank_profile_when_cookie_expired(self):
        client = XhsClient("a1=test; web_session=test", {})
        html = '<script>window.__INITIAL_STATE__={"user":{"userPageData":{}}}</script>'
        with mock.patch.object(client, "_fetch_html", return_value=html):
            with self.assertRaisesRegex(Exception, "Cookie"):
                client.fetch_account_profile("5f1c2a3b4c5d6e7f8091a2b3")

    def test_extract_initial_state_tolerates_undefined(self):
        html = '<script>window.__INITIAL_STATE__={"a":undefined,"user":{}}</script>'
        state = xhs_profile.extract_initial_state(html)
        self.assertIsNone(state["a"])

    def test_resolve_account_input(self):
        user_id = "5f1c2a3b4c5d6e7f8091a2b3"
        self.assertEqual(
            xhs_profile.resolve_account_input(user_id),
            (user_id, f"https://www.xiaohongshu.com/user/profile/{user_id}"),
        )
        self.assertEqual(
            xhs_profile.resolve_account_input(
                f"快来看 https://www.xiaohongshu.com/user/profile/{user_id}?xsec_token=abc 的主页"
            )[0],
            user_id,
        )
        with self.assertRaises(InputError):
            xhs_profile.resolve_account_input(
                "https://www.xiaohongshu.com/explore/7c2d4e6f8a9b0c1d2e3f4a5e"
            )

    def test_client_fetches_profile_and_first_notes(self):
        import json
        user_id = "5f1c2a3b4c5d6e7f8091a2b3"
        cards = [{
            "id": f"7c2d4e6f8a9b0c1d2e3f4a5{index}",
            "xsecToken": f"token-{index}",
            "noteCard": {
                "displayTitle": f"笔记{index}",
                "type": "normal",
                "time": 1795774954000 + index,
                "user": {"userId": user_id, "nickName": "作者"},
                "interactInfo": {"likedCount": str(index)},
                "cover": {"infoList": [{"url": f"https://a/{index}.jpg"}]},
            },
        } for index in range(3)]
        state = {
            "user": {
                "userPageData": {
                    "basicInfo": {"nickname": "作者", "imageb": "https://a/avatar.jpg"},
                    "interactions": [{"type": "fans", "name": "粉丝", "count": "109"}],
                    "posted": 3,
                },
                "notes": [cards],
            }
        }
        html = "<script>window.__INITIAL_STATE__=" + json.dumps(state) + "</script>"
        client = XhsClient("a=b", {}, logger=None)
        with mock.patch.object(client, "_fetch_html", return_value=html):
            payload = client.fetch_account(user_id, limit=2, with_detail=False)
        self.assertEqual(payload["profile"]["nickname"], "作者")
        self.assertEqual(payload["profile"]["follower_count"], 109)
        self.assertEqual(len(payload["notes"]), 2)
        self.assertEqual(payload["notes"][0]["note_id"], "7c2d4e6f8a9b0c1d2e3f4a50")
        self.assertEqual(payload["notes"][0]["title"], "笔记0")
        self.assertEqual(payload["notes"][0]["cover_url"], "https://a/0.jpg")

    def test_search_card(self):
        item = {
            "id": NOTE_ID,
            "xsec_token": "token-1",
            "note_card": {
                "type": "normal",
                "display_title": "周末露营",
                "user": {"user_id": "u1", "nickname": "小明", "avatar": "https://a/avatar.jpg"},
                "interact_info": {
                    "liked_count": "1.2万",
                    "collected_count": "34",
                    "comment_count": "5",
                    "shared_count": "6",
                },
                "image_list": [
                    {"url": "https://a/1.jpg"},
                    {"url_default": "https://a/2.jpg"},
                ],
            },
        }
        note = parsing.note_from_search_item(item)
        self.assertEqual(note["note_id"], NOTE_ID)
        self.assertEqual(note["title"], "周末露营")
        self.assertEqual(note["author_name"], "小明")
        self.assertEqual(note["image_urls"], ["https://a/1.jpg", "https://a/2.jpg"])
        self.assertEqual(note["stats"]["liked_count"], 12000)
        self.assertEqual(note["stats"]["share_count"], 6)
        self.assertIn("xsec_token=token-1", note["share_url"])
        self.assertFalse(note["detail_ok"])

    def test_user_posted_flat_card(self):
        item = {
            "note_id": NOTE_ID,
            "xsec_token": "token-flat",
            "display_title": "主页笔记",
            "type": "normal",
            "user": {"user_id": "u2", "nickname": "小红", "avatar": "https://a/avatar2.jpg"},
            "interact_info": {"liked_count": "88"},
            "cover": {"url_default": "https://a/cover2.jpg"},
        }
        note = parsing.note_from_search_item(item)
        self.assertEqual(note["note_id"], NOTE_ID)
        self.assertEqual(note["title"], "主页笔记")
        self.assertEqual(note["author_name"], "小红")
        self.assertEqual(note["cover_url"], "https://a/cover2.jpg")
        self.assertEqual(note["stats"]["liked_count"], 88)
        self.assertIn("xsec_token=token-flat", note["share_url"])
        self.assertFalse(note["detail_ok"])

    def test_feed_video_and_merge(self):
        base = parsing.note_from_search_item({
            "id": NOTE_ID,
            "xsec_token": "token-2",
            "note_card": {
                "type": "video",
                "display_title": "旧标题",
                "user": {"user_id": "u1", "nickname": "小明"},
                "image_list": [{"url": "https://a/cover.jpg"}],
                "interact_info": {"liked_count": "10"},
            },
        })
        feed = {
            "id": NOTE_ID,
            "note_card": {
                "note_id": NOTE_ID,
                "type": "video",
                "title": "新标题",
                "desc": "正文第一行\n正文第二行",
                "time": 1795879499000,
                "user": {"user_id": "u1", "nickname": "小明", "avatar": "https://a/avatar.jpg"},
                "interact_info": {
                    "liked_count": "2.5万",
                    "collected_count": "100",
                    "comment_count": "20",
                    "share_count": "30",
                },
                "image_list": [{"url": "https://a/cover.jpg"}],
                "video": {
                    "media": {
                        "stream": {
                            "EF4": [{"master_url": "https://video/a.mp4"}],
                            "EF5": [],
                        }
                    }
                },
                "tag_list": [{"name": "露营"}, {"name": "南京"}],
            },
        }
        detail = parsing.note_from_feed_item(feed, base=base)
        self.assertEqual(detail["create_time"], 1795879499)
        self.assertEqual(detail["video_url"], "https://video/a.mp4")
        self.assertEqual(detail["tags"], ["露营", "南京"])
        self.assertTrue(detail["detail_ok"])
        merged = parsing.merge_note(base, detail)
        self.assertEqual(merged["title"], "新标题")
        self.assertEqual(merged["content"], "正文第一行\n正文第二行")
        self.assertEqual(merged["stats"]["liked_count"], 25000)
        self.assertIn("xsec_token=token-2", merged["share_url"])

    def test_detail_failure_keeps_card(self):
        base = parsing.note_from_search_item({
            "id": NOTE_ID,
            "note_card": {"display_title": "卡片标题", "type": "normal"},
        })
        merged = parsing.merge_note(base, None)
        self.assertEqual(merged["title"], "卡片标题")
        self.assertFalse(merged["detail_ok"])

    def test_risk_codes(self):
        self.assertIsNotNone(parsing.risk_from_payload(461, {"code": 300031}))
        self.assertIsNotNone(parsing.risk_from_payload(200, {"code": -101, "success": False}))
        self.assertIsNone(parsing.risk_from_payload(200, {"code": 0, "success": True}))

    def test_curl_cookie(self):
        raw = (
            "curl --url 'https://edith.xiaohongshu.com/api/sns/web/v1/feed' \\\n"
            "  -H 'Cookie: a1=one; web_session=two; xsecappid=xhs-pc-web' \\\n"
            "  -H 'User-Agent: Chrome/157.0.0.0'"
        )
        cookies, header = parse_cookie(raw)
        self.assertEqual(cookies["a1"], "one")
        self.assertEqual(cookies["web_session"], "two")
        self.assertEqual(cookies["xsecappid"], "xhs-pc-web")
        self.assertIn("web_session=two", header)
        self.assertNotIn("Chrome", header)


if __name__ == "__main__":
    unittest.main()

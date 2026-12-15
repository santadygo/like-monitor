#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""HTTP 直连模块的参数顺序 / 签名格式测试（不访问网络）。"""
import hashlib
import unittest

try:
    from panel_metrics.collect import direct as hc
except Exception as exc:  # pragma: no cover - 依赖缺失时跳过
    hc = None
    IMPORT_ERROR = f"{type(exc).__name__}: {exc}"
else:
    IMPORT_ERROR = ""

from panel_metrics.collect.parsing import parse_legacy_profile


class _FakeSigner:
    def generate_abogus(self, query, method):
        return "fake-x-bogus", "fake-a-bogus"


def _session(**overrides):
    values = dict(
        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/157.0.0.0 Safari/537.36",
        webid="7708303247320073770",
        uifid="UIFID_TEST",
        ms_token="MSTOKEN_TEST",
        verify_fp="verify_fp_test",
        screen_width="1440",
        screen_height="900",
        cpu_core_num="24",
        device_memory="32",
        downlink="1.55",
        round_trip_time="100",
        browser_version="157.0.0.0",
        own_sec_uid="",
        signer=_FakeSigner(),
    )
    values.update(overrides)
    return hc.Session(**values)


@unittest.skipUnless(
    hc is not None and hc.available(),
    f"HTTP 模块不可用（third_party/f2_abogus 或 gmssl 缺失）：{IMPORT_ERROR or (hc.import_error() if hc else '')}",
)
class HttpCollectorTest(unittest.TestCase):
    def test_profile_parameter_order_and_values(self):
        params = hc.profile_params(_session(), "SEC_TEST")
        keys = list(params)
        self.assertEqual(keys[0], "device_platform")
        self.assertEqual(keys[1], "aid")
        self.assertEqual(keys[2], "channel")
        self.assertEqual(keys[3], "publish_video_strategy_type")
        self.assertIn("sec_user_id", keys)
        self.assertEqual(params["screen_width"], "1440")
        self.assertEqual(params["screen_height"], "900")
        self.assertEqual(params["cpu_core_num"], "24")
        self.assertEqual(params["device_memory"], "32")
        self.assertEqual(params["downlink"], "1.55")
        self.assertEqual(params["round_trip_time"], "100")
        self.assertEqual(params["browser_version"], "157.0.0.0")
        self.assertEqual(params["version_code"], "170400")
        self.assertEqual(params["webid"], "7708303247320073770")
        self.assertEqual(params["uifid"], "UIFID_TEST")
        self.assertIn("a_bogus", params)
        self.assertEqual(params["a_bogus"], "fake-a-bogus")
        # a_bogus 必须在 verifyFp/fp 之前
        self.assertLess(keys.index("a_bogus"), keys.index("verifyFp"))
        self.assertLess(keys.index("verifyFp"), keys.index("fp"))

    def test_post_parameter_order_and_values(self):
        params = hc.post_params(_session(), "SEC_TEST")
        self.assertEqual(params["count"], "18")
        self.assertEqual(params["from_user_page"], "1")
        self.assertEqual(params["version_code"], "290100")
        self.assertEqual(params["version_name"], "29.1.0")
        self.assertEqual(params["whale_cut_token"], "")
        self.assertEqual(params["max_cursor"], "0")
        keys = list(params)
        self.assertLess(keys.index("a_bogus"), keys.index("verifyFp"))
        self.assertLess(keys.index("verifyFp"), keys.index("fp"))

    def test_post_from_user_page_zero_for_own_account(self):
        params = hc.post_params(_session(own_sec_uid="SELF"), "SELF")
        self.assertEqual(params["from_user_page"], "0")

    def test_canonical_query_reecoded(self):
        self.assertEqual(
            hc._canonical_query("a=1&b=x%2Fy&c=%E4%B8%AD%E6%96%87"),
            "a=1&b=x%2Fy&c=%E4%B8%AD%E6%96%87",
        )
        self.assertEqual(
            hc._canonical_query("uifid=U%2F1&name=a+b"),
            "uifid=U%2F1&name=a%20b",
        )

    def test_web_sign_is_deterministic_and_keeps_query_order(self):
        url = (
            "https://www.douyin.com/aweme/v1/web/aweme/post/"
            "?device_platform=webapp&uifid=U%2F1&msToken=abc"
        )
        signed = hc.sign_web_url(url, "U/1", ts=1700000000)
        self.assertIn("timestamp=1700000000", signed)
        self.assertRegex(signed, r"x-secsdk-web-signature=[0-9a-f]{32}")
        self.assertTrue(signed.startswith("https://www.douyin.com/aweme/v1/web/aweme/post/?"))
        self.assertIn("device_platform=webapp&uifid=U%2F1&msToken=abc&timestamp=", signed)
        self.assertEqual(signed, hc.sign_web_url(url, "U/1", ts=1700000000))
        # 签名格式：md5(uifid_timestamp_CONST_canonical_query)
        canonical = hc._canonical_query("device_platform=webapp&uifid=U%2F1&msToken=abc")
        plain = f"U/1_1700000000_{hc.WEBSIGN_CONST}_{canonical}&timestamp=1700000000"
        self.assertEqual(
            signed.rsplit("=", 1)[1],
            hashlib.md5(plain.encode("utf-8")).hexdigest(),
        )

    def test_headers_include_browser_context(self):
        headers = hc._headers(_session(), "SEC_TEST")
        self.assertEqual(headers["referer"], "https://www.douyin.com/user/SEC_TEST")
        self.assertEqual(headers["uifid"], "UIFID_TEST")
        self.assertIn("Chrome/157", headers["user-agent"])
        self.assertIn('"Google Chrome";v="157"', headers["sec-ch-ua"])
        self.assertEqual(headers["sec-ch-ua-mobile"], "?0")
        self.assertEqual(headers["sec-ch-ua-platform"], '"Windows"')

    def test_legacy_profile_uses_mplatform_followers(self):
        body = {
            "status_code": 0,
            "user_info": {
                "sec_uid": "SEC_TEST",
                "nickname": "示例账号一",
                "following_count": 89,
                "mplatform_followers_count": 33609000,
                "signature": "sig",
                "avatar_thumb": {"url_list": ["https://cdn.example.com/a.jpg"]},
            },
        }
        parsed = parse_legacy_profile(body, "SEC_TEST")
        self.assertEqual(parsed["follower_count"], 33609000)
        self.assertEqual(parsed["following_count"], 89)
        self.assertEqual(parsed["nickname"], "示例账号一")
        self.assertEqual(parsed["source"], "iesdouyin_user_info")
        self.assertEqual(parsed["avatar_url"], "https://cdn.example.com/a.jpg")

    def test_legacy_profile_rejects_wrong_account(self):
        body = {"status_code": 0, "user_info": {"sec_uid": "OTHER", "mplatform_followers_count": 1}}
        self.assertEqual(parse_legacy_profile(body, "SEC_TEST"), {})

    def test_metric_defaults(self):
        self.assertEqual(hc._metric(None, "1440"), "1440")
        self.assertEqual(hc._metric(0, "100"), "100")
        self.assertEqual(hc._metric("1.55", "10"), "1.55")
        self.assertEqual(hc._metric(24, "8"), "24")
        self.assertEqual(hc._metric(24.0, "8"), "24")


if __name__ == "__main__":
    unittest.main()

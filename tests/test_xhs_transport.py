#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""小红书主页传输层测试：urllib 默认、curl_cffi 可选、登录跳转识别。"""
import io
import sys
import types
import unittest
import urllib.error
from unittest import mock

from panel_metrics.collect import xhs_transport
from panel_metrics.collect.errors import CollectorError
from panel_metrics.collect.xhs import XhsClient
from panel_metrics.collect.xhs_transport import HtmlResponse, fetch


class FakeHttpResponse:
    status = 200

    def __init__(self, body=b"<html>ok</html>", url="https://www.xiaohongshu.com/user/profile/u1"):
        self.body = body
        self.url = url

    def read(self):
        return self.body

    def geturl(self):
        return self.url

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class XhsTransportTest(unittest.TestCase):
    def test_unknown_transport_is_rejected(self):
        with self.assertRaisesRegex(CollectorError, "未知的小红书传输方式"):
            fetch("https://example.com", {}, 1, transport="nope")

    def test_urllib_returns_status_url_and_text(self):
        with mock.patch(
            "panel_metrics.collect.xhs_transport.urllib.request.urlopen",
            return_value=FakeHttpResponse(),
        ):
            response = fetch("https://example.com", {}, 1, transport="urllib")
        self.assertEqual(response.status, 200)
        self.assertEqual(response.final_url, "https://www.xiaohongshu.com/user/profile/u1")
        self.assertEqual(response.text, "<html>ok</html>")

    def test_urllib_http_error_returns_body_instead_of_raising(self):
        error = urllib.error.HTTPError(
            "https://example.com", 403, "Forbidden", {},
            io.BytesIO(b"<html>denied</html>"),
        )
        with mock.patch(
            "panel_metrics.collect.xhs_transport.urllib.request.urlopen",
            side_effect=error,
        ):
            response = fetch("https://example.com", {}, 1, transport="urllib")
        self.assertEqual(response.status, 403)
        self.assertEqual(response.text, "<html>denied</html>")

    def test_curl_cffi_missing_is_non_retryable(self):
        with mock.patch.dict(sys.modules, {"curl_cffi": None}):
            with self.assertRaises(CollectorError) as raised:
                fetch("https://example.com", {}, 1, transport="curl_cffi")
        self.assertFalse(raised.exception.retryable)
        self.assertIn("curl_cffi", str(raised.exception))

    def test_curl_cffi_uses_session_and_returns_text(self):
        fake_module = types.ModuleType("curl_cffi")
        fake_requests = mock.Mock()
        fake_module.requests = fake_requests
        response = mock.Mock(
            status_code=200,
            url="https://www.xiaohongshu.com/user/profile/u1",
            text="<html>cffi</html>",
        )
        fake_requests.Session.return_value.get.return_value = response

        with mock.patch.dict(sys.modules, {"curl_cffi": fake_module}):
            result = fetch(
                "https://example.com", {"Cookie": "a=b"}, 3,
                transport="curl_cffi", impersonate="chrome",
            )

        self.assertEqual(result.status, 200)
        self.assertEqual(result.final_url, "https://www.xiaohongshu.com/user/profile/u1")
        self.assertEqual(result.text, "<html>cffi</html>")
        fake_requests.Session.assert_called_once_with(impersonate="chrome")
        fake_requests.Session.return_value.close.assert_called_once()

    def test_client_passes_configured_transport(self):
        client = XhsClient(
            "a1=test; web_session=test",
            {"xhs_transport": "curl_cffi", "xhs_tls_impersonate": "chrome136"},
        )
        with mock.patch.object(
            xhs_transport, "fetch",
            return_value=HtmlResponse(200, "https://www.xiaohongshu.com/user/profile/u1", "<html>ok</html>"),
        ) as fetch_mock:
            html = client._fetch_html("https://www.xiaohongshu.com/user/profile/u1")
        self.assertEqual(html, "<html>ok</html>")
        self.assertEqual(fetch_mock.call_args.kwargs["transport"], "curl_cffi")
        self.assertEqual(fetch_mock.call_args.kwargs["impersonate"], "chrome136")

    def test_client_marks_login_redirect_as_cookie_failure(self):
        client = XhsClient("a1=test; web_session=test", {})
        with mock.patch.object(
            xhs_transport, "fetch",
            return_value=HtmlResponse(200, "https://www.xiaohongshu.com/login", "login"),
        ):
            with self.assertRaisesRegex(CollectorError, "Cookie"):
                client._fetch_html("https://www.xiaohongshu.com/user/profile/u1")


if __name__ == "__main__":
    unittest.main()

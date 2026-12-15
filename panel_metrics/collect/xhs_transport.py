"""小红书主页 HTML 传输层。

默认保持 urllib；开启 ``xhs_transport=curl_cffi`` 后使用 curl_cffi 的
Chrome TLS 指纹。这里只负责发请求和返回原始 HTML，不解析页面，也不处理
登录态；Cookie 失效仍由 XhsClient 统一判断。
"""
from __future__ import annotations

import urllib.error
import urllib.request
from dataclasses import dataclass

from panel_metrics.collect.errors import CollectorError

TRANSPORTS = ("urllib", "curl_cffi")


@dataclass(frozen=True)
class HtmlResponse:
    status: int
    final_url: str
    text: str


def fetch(url: str, headers: dict, timeout: float, transport: str = "urllib",
          impersonate: str = "chrome") -> HtmlResponse:
    """按配置抓取一页 HTML，返回状态码、最终 URL 和正文。"""
    mode = str(transport or "urllib").strip().lower()
    if mode in ("urllib", "default", "http"):
        return _fetch_urllib(url, headers, timeout)
    if mode in ("curl_cffi", "curl", "tls"):
        return _fetch_curl_cffi(url, headers, timeout, impersonate)
    raise CollectorError(
        f"未知的小红书传输方式：{transport!r}（可选 urllib / curl_cffi）",
        retryable=False,
    )


def _fetch_urllib(url: str, headers: dict, timeout: float) -> HtmlResponse:
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return HtmlResponse(
                status=int(getattr(response, "status", 200)),
                final_url=str(getattr(response, "geturl", lambda: url)()),
                text=response.read().decode("utf-8", "ignore"),
            )
    except urllib.error.HTTPError as exc:
        try:
            text = exc.read().decode("utf-8", "ignore")
        except Exception:
            text = ""
        return HtmlResponse(
            status=int(exc.code),
            final_url=str(exc.geturl() or url),
            text=text,
        )
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise CollectorError(
            f"小红书主页请求失败：{type(exc).__name__}: {exc}"
        ) from exc


def _fetch_curl_cffi(url: str, headers: dict, timeout: float,
                     impersonate: str) -> HtmlResponse:
    try:
        from curl_cffi import requests as curl_requests
    except ImportError as exc:
        raise CollectorError(
            "已开启 xhs_transport=curl_cffi，但未安装 curl_cffi；"
            "请执行 python -m pip install curl_cffi",
            retryable=False,
        ) from exc

    session = None
    try:
        session = curl_requests.Session(impersonate=impersonate or "chrome")
        response = session.get(
            url,
            headers=headers,
            timeout=timeout,
            allow_redirects=True,
        )
        return HtmlResponse(
            status=int(response.status_code),
            final_url=str(response.url or url),
            text=str(response.text or ""),
        )
    except Exception as exc:
        raise CollectorError(
            f"小红书 curl_cffi 请求失败：{type(exc).__name__}: {exc}"
        ) from exc
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:
                pass

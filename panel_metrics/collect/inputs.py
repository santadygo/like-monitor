"""账号输入解析：sec_uid、主页链接、短链与分享文案。"""
from __future__ import annotations

import http.client
import re
import urllib.parse

from panel_metrics.collect.errors import InputError
from panel_metrics.config import chrome_ua

SEC_UID_RE = re.compile(r"MS4wLjABAAAA[0-9A-Za-z_-]+")
USER_PATH_RE = re.compile(r"/user/([0-9A-Za-z_-]+)")


def resolve_short_url(url: str, timeout: float = 10) -> str:
    """只读短链的第一跳 Location，不下载落地页。"""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return url
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    conn_cls = (
        http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
    )
    conn = conn_cls(parsed.netloc, timeout=timeout)
    try:
        conn.request(
            "GET",
            path,
            headers={
                "User-Agent": chrome_ua(),
                "Accept-Language": "zh-CN,zh;q=0.9",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            },
        )
        resp = conn.getresponse()
        status = resp.status
        location = resp.getheader("Location") or ""
        try:
            resp.read(1024)
        except Exception:
            pass
    finally:
        conn.close()
    if status in (301, 302, 303, 307, 308) and location:
        return urllib.parse.urljoin(url, location)
    return url


def resolve_account_input(text: str) -> tuple[str, str]:
    """把 sec_uid / 主页链接 / 短链 / 分享文案解析为 (sec_uid, profile_url)。"""
    text = (text or "").strip()
    if not text:
        raise InputError("请输入抖音主页链接或 sec_uid")

    match = SEC_UID_RE.search(text)
    if match:
        sec_uid = match.group(0)
        return sec_uid, f"https://www.douyin.com/user/{sec_uid}"

    if text.startswith(("http://", "https://")):
        try:
            final_url = resolve_short_url(text)
        except Exception as exc:
            raise InputError(f"短链解析失败：{exc}") from exc
        match = SEC_UID_RE.search(final_url) or USER_PATH_RE.search(final_url)
        if match:
            sec_uid = match.group(1) if match.re is USER_PATH_RE else match.group(0)
            return sec_uid, f"https://www.douyin.com/user/{sec_uid}"
        raise InputError("链接里没有找到 sec_uid，请粘贴抖音主页链接")

    raise InputError("无法识别，请粘贴抖音主页链接（https://www.douyin.com/user/...）或 sec_uid")

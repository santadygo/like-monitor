"""错误信息脱敏：面板与告警只展示安全文本。"""
from __future__ import annotations

import re

_TOKEN = re.compile(r"(github_pat_[A-Za-z0-9_]{10,}|gh[pousr]_[A-Za-z0-9]{10,})")
_COOKIE = re.compile(r"(sessionid|passport_csrf_token|ttwid|odin_tt)=([^;,\s]+)")


def redact(text: str, limit: int = 240) -> str:
    value = str(text or "").replace("\n", " ").strip()
    value = _TOKEN.sub("<已隐藏-令牌>", value)
    value = _COOKIE.sub(r"\1=<已隐藏>", value)
    return value[:limit]

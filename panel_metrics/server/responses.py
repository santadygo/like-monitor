"""统一 HTTP 响应封装。

所有 API 返回同一信封：成功 {"ok": true, "data": ...}，
失败 {"ok": false, "error": "..."}。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field


@dataclass
class Response:
    status: int
    body: bytes
    content_type: str
    headers: dict[str, str] = field(default_factory=dict)


def json_response(data, status: int = 200) -> Response:
    body = json.dumps(
        {"ok": True, "data": data}, ensure_ascii=False, default=str
    ).encode("utf-8")
    return Response(status, body, "application/json; charset=utf-8")


def error_response(message: str, status: int = 400) -> Response:
    body = json.dumps(
        {"ok": False, "error": message}, ensure_ascii=False
    ).encode("utf-8")
    return Response(status, body, "application/json; charset=utf-8")


def bytes_response(body: bytes, content_type: str, filename: str | None = None) -> Response:
    headers = {}
    if filename:
        headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return Response(200, body, content_type, headers)


def read_json(handler) -> dict:
    length = int(handler.headers.get("Content-Length") or 0)
    if length > 1_000_000:
        raise ValueError("请求体过大")
    raw = handler.rfile.read(length) if length else b"{}"
    data = json.loads(raw.decode("utf-8") or "{}")
    if not isinstance(data, dict):
        raise ValueError("JSON 必须是对象")
    return data

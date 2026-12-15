"""小红书账号、笔记读取与采集任务路由。"""
from __future__ import annotations

import csv
import io
import urllib.error
import urllib.request
from urllib.parse import urlparse

from panel_metrics import config, timeutil
from panel_metrics.collect.errors import InputError
from panel_metrics.collect.xhs_profile import resolve_account_input
from panel_metrics.server.context import Context, query_int
from panel_metrics.server.responses import Response, bytes_response, error_response, json_response


def _is_xhs_image_host(host: str) -> bool:
    """只代理小红书图片 CDN，避免把接口变成任意 URL 代理。"""
    host = (host or "").lower().rstrip(".")
    return host == "xhscdn.com" or host.endswith(".xhscdn.com")


def cover_image(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    """同源代理小红书封面，规避 CDN 防盗链与 HEIC 在 Chrome 下不显示的问题。"""
    raw = str((query.get("url") or [""])[0] or "").strip()
    if not raw or len(raw) > 4096:
        return error_response("图片地址不合法", 400)
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"} or not _is_xhs_image_host(parsed.hostname or ""):
        return error_response("只允许小红书图片 CDN", 400)
    request = urllib.request.Request(
        raw,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            "Referer": "https://www.xiaohongshu.com/",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            data = response.read(8 * 1024 * 1024 + 1)
            content_type = (response.headers.get("Content-Type") or "").split(";")[0].strip()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return error_response(f"封面读取失败: {exc}", 502)
    if len(data) > 8 * 1024 * 1024:
        return error_response("封面过大", 413)
    if content_type not in {"image/jpeg", "image/png", "image/webp", "image/gif"}:
        return error_response("封面不是可显示的图片格式", 415)
    return Response(
        200,
        data,
        content_type,
        {"Cache-Control": "public, max-age=86400", "X-Content-Type-Options": "nosniff"},
    )


def _accounts_payload(ctx: Context) -> dict:
    return {
        "accounts": ctx.db.list_xhs_accounts(),
        "stats": ctx.db.xhs_stats(),
        "cookie": config.xhs_cookie_summary(ctx.cfg),
        "platform": "xhs",
    }


def list_accounts(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    return json_response(_accounts_payload(ctx))


def create_account(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    text = (
        str(payload.get("user_id") or "").strip()
        or str(payload.get("profile_url") or "").strip()
        or str(payload.get("input") or "").strip()
    )
    try:
        user_id, profile_url = resolve_account_input(text)
    except InputError as exc:
        return error_response(str(exc), 400)
    profile = {
        "user_id": user_id,
        "profile_url": profile_url,
        "nickname": str(payload.get("name") or "").strip(),
    }
    account = ctx.db.upsert_xhs_account(profile)
    return json_response({"account": account}, 201)


def update_account(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    account_id = int(params["id"])
    account = ctx.db.get_xhs_account(account_id)
    if not account:
        return error_response("小红书账号不存在", 404)
    if "enabled" not in payload:
        return error_response("只支持修改 enabled", 400)
    enabled = payload.get("enabled")
    if not isinstance(enabled, bool):
        return error_response("enabled 必须是布尔值", 400)
    ok = ctx.db.set_xhs_account_enabled(account_id, enabled)
    return json_response({
        "enabled": enabled,
        "message": "已恢复采集" if enabled else "已暂停采集",
    }, 200 if ok else 404)


def delete_account(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    if ctx.xhs_manager and ctx.xhs_manager.status().get("running"):
        return error_response("采集进行中，请等采集结束后再删除", 409)
    ok = ctx.db.delete_xhs_account(int(params["id"]))
    return json_response({"deleted": ok}, 200 if ok else 404)


def list_notes(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    raw = (query.get("account_id") or [None])[0]
    account_id = None
    if raw:
        try:
            account_id = int(raw)
        except (TypeError, ValueError):
            return error_response("account_id 不合法", 400)
    limit = query_int(query, "limit", 100, 1, 1000)
    return json_response({
        "notes": ctx.db.xhs_notes(account_id=account_id, limit=limit),
        "account_id": account_id,
    })


def account_notes(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    account_id = int(params["id"])
    account = ctx.db.get_xhs_account(account_id)
    if not account:
        return error_response("小红书账号不存在", 404)
    limit = query_int(query, "limit", 100, 1, 1000)
    return json_response({
        "account": account,
        "notes": ctx.db.xhs_notes(account_id=account_id, limit=limit),
    })


def account_snapshots(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    account_id = int(params["id"])
    if not ctx.db.get_xhs_account(account_id):
        return error_response("小红书账号不存在", 404)
    limit = query_int(query, "limit", 300, 1, 5000)
    return json_response({
        "account_id": account_id,
        "snapshots": ctx.db.xhs_account_snapshots(account_id, limit=limit),
    })


def note_snapshots(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    note_id = str(params.get("id") or "")
    limit = query_int(query, "limit", 300, 1, 1000)
    since = (query.get("since") or [None])[0]
    return json_response({
        "note_id": note_id,
        "snapshots": ctx.db.xhs_note_snapshots(note_id, limit=limit, since=since),
    })


def start_collect(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    if ctx.xhs_manager is None:
        return error_response("小红书采集器未初始化", 500)
    raw_id = payload.get("account_id")
    try:
        account_id = int(raw_id) if raw_id not in (None, "") else None
    except (TypeError, ValueError):
        return error_response("account_id 不合法", 400)
    raw_limit = payload.get("limit")
    try:
        limit = int(raw_limit) if raw_limit not in (None, "") else None
    except (TypeError, ValueError):
        return error_response("limit 不合法", 400)
    started, message = ctx.xhs_manager.start(
        account_id=account_id, trigger="manual",
        with_detail=bool(payload.get("with_detail", True)),
        limit=max(1, min(50, limit)) if limit is not None else None,
    )
    return json_response({"started": started, "message": message},
                         202 if started else 409)


def collect_status(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    status = ctx.xhs_manager.status() if ctx.xhs_manager else {}
    return json_response({
        "collector": status,
        "stats": ctx.db.xhs_stats(),
        "cookie": config.xhs_cookie_summary(ctx.cfg),
        "runs": ctx.db.list_runs(limit=20, platform="xhs"),
    })


def export_csv(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    """导出账号笔记与最新互动快照。"""
    raw_id = (query.get("account_id") or [None])[0]
    try:
        account_id = int(raw_id) if raw_id else None
    except (TypeError, ValueError):
        return error_response("account_id 不合法", 400)
    notes = ctx.db.xhs_notes(account_id=account_id, limit=2000)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "笔记ID", "标题", "作者", "发布时间", "类型", "正文", "图片链接",
        "视频链接", "标签", "点赞", "收藏", "评论", "分享", "采集时间", "笔记链接",
    ])
    for note in notes:
        snap = note.get("latest") or {}
        writer.writerow([
            note["note_id"],
            note.get("title") or "",
            note.get("author_name") or "",
            timeutil.ts_to_iso(note.get("create_time")) or "",
            note.get("note_type") or "",
            note.get("content") or "",
            " ".join(note.get("image_urls") or []),
            note.get("video_url") or "",
            " ".join(note.get("tags") or []),
            snap.get("liked_count", ""),
            snap.get("collected_count", ""),
            snap.get("comment_count", ""),
            snap.get("share_count", ""),
            snap.get("collected_at", ""),
            note.get("share_url") or "",
        ])
    text = "\ufeff" + buf.getvalue()
    fname = f"panel-metrics-xhs-{timeutil.now():%Y%m%d-%H%M}.csv"
    return bytes_response(text.encode("utf-8"), "text/csv; charset=utf-8", fname)

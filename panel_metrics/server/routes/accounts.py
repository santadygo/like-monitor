"""账号路由：搜索、增删改查与历史。"""
from __future__ import annotations

from datetime import timedelta

from panel_metrics import config, timeutil
from panel_metrics.collect.browser import search_accounts
from panel_metrics.collect.errors import InputError
from panel_metrics.collect.inputs import resolve_account_input
from panel_metrics.server.context import Context, query_int
from panel_metrics.server.responses import Response, error_response, json_response


def _downsample(rows: list[dict], max_points: int = 2000) -> tuple[list[dict], bool]:
    if len(rows) <= max_points:
        return rows, False
    step = max(1, (len(rows) + max_points - 1) // max_points)
    sampled = rows[::step]
    if sampled[-1]["id"] != rows[-1]["id"]:
        sampled.append(rows[-1])
    return sampled, True


def _account_set_readonly(ctx: Context) -> str:
    if bool(ctx.cfg.get("collect_enabled", True)):
        return ""
    return (
        "本机处于云端单写模式，账号集合只读；如需新增或删除账号，"
        "请先把 data/config.json 的 collect_enabled 改为 true，"
        "完成 seed 同步后再关闭本机采集。"
    )


def get_followers(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    account_id = int(params["id"])
    account = ctx.db.get_account(account_id)
    if not account:
        return error_response("账号不存在", 404)
    hours = query_int(query, "hours", 0, low=0, high=24 * 365)
    since = (
        (timeutil.now() - timedelta(hours=hours)).isoformat(timespec="seconds")
        if hours else None
    )
    rows = ctx.db.account_snapshots(account_id, limit=None, since=since)
    snapshots, downsampled = (rows, False) if since else _downsample(rows)
    return json_response({
        "account": {
            "id": account["id"],
            "nickname": account.get("nickname") or "",
            "sec_uid": account.get("sec_uid") or "",
        },
        "snapshots": snapshots,
        "downsampled": downsampled,
    })


def get_account_videos(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    account_id = int(params["id"])
    account = ctx.db.get_account(account_id)
    if not account:
        return error_response("账号不存在", 404)
    videos = ctx.db.latest_videos(account_id, limit=None)
    return json_response({
        "account": {
            "id": account["id"],
            "nickname": account.get("nickname") or "",
            "sec_uid": account.get("sec_uid") or "",
        },
        "videos": videos,
        "total": len(videos),
    })


def get_video_snapshots(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    aweme_id = params["id"]
    hours = query_int(query, "hours", 0, low=0, high=24 * 365)
    since = (
        (timeutil.now() - timedelta(hours=hours)).isoformat(timespec="seconds")
        if hours else None
    )
    rows = ctx.db.video_snapshots(aweme_id, limit=None, since=since)
    snapshots, downsampled = (rows, False) if since else _downsample(rows)
    return json_response({
        "video": ctx.db.get_video(aweme_id),
        "snapshots": snapshots,
        "downsampled": downsampled,
    })


def search(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    keyword = (payload.get("keyword") or "").strip()
    candidates = search_accounts(
        keyword, ctx.cfg, config.read_cookie(ctx.cfg), limit=10,
    )
    existing = {account["sec_uid"] for account in ctx.db.list_accounts()}
    for item in candidates:
        item["added"] = item["sec_uid"] in existing
    return json_response({"keyword": keyword, "candidates": candidates})


def create(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    readonly = _account_set_readonly(ctx)
    if readonly:
        return error_response(readonly, 409)
    payload = payload
    text = (payload.get("sec_uid") or "").strip() or (payload.get("input") or "").strip()
    try:
        sec_uid, profile_url = resolve_account_input(text)
    except InputError as exc:
        return error_response(str(exc), 400)
    account = ctx.db.upsert_account(
        sec_uid,
        profile_url,
        nickname=(payload.get("name") or "").strip() or None,
        group_name=(payload.get("group_name") or "").strip() or None,
        tags=(payload.get("tags") or "").strip() or None,
    )
    started, message = ctx.manager.start(account_id=int(account["id"]), trigger="add")
    return json_response({"account": account, "collecting": started, "message": message})


def update(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    account_id = int(params["id"])
    if ctx.db.get_account(account_id) is None:
        return error_response("账号不存在", 404)

    if "enabled" in payload:
        enabled = payload.get("enabled")
        if not isinstance(enabled, bool):
            return error_response("enabled 必须是布尔值", 400)
        ok = ctx.db.set_account_enabled(account_id, enabled)
        return json_response({
            "enabled": enabled,
            "message": "已恢复采集" if enabled else "已暂停采集",
        }, 200 if ok else 404)

    group_name = payload.get("group_name")
    tags = payload.get("tags")
    if group_name is not None and not isinstance(group_name, str):
        return error_response("group_name 必须是字符串", 400)
    if tags is not None and not isinstance(tags, str):
        return error_response("tags 必须是字符串", 400)
    ok = ctx.db.update_account_meta(
        account_id,
        group_name=(group_name or "").strip() if group_name is not None else None,
        tags=(tags or "").strip() if tags is not None else None,
    )
    return json_response({"updated": ok}, 200 if ok else 404)


def delete(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    readonly = _account_set_readonly(ctx)
    if readonly:
        return error_response(readonly, 409)
    if ctx.manager.status().get("running"):
        return error_response("采集进行中，请等采集结束后再删除", 409)
    ok = ctx.db.delete_account(int(params["id"]))
    return json_response({"deleted": ok}, 200 if ok else 404)

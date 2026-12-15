"""采集任务与数据导出路由。"""
from __future__ import annotations

import csv
import io

from panel_metrics import timeutil
from panel_metrics.server.context import Context
from panel_metrics.server.responses import Response, bytes_response, json_response


def start_collect(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    account_id = payload.get("account_id")
    started, message = ctx.manager.start(
        account_id=int(account_id) if account_id else None,
        trigger="manual",
        failed_only=bool(payload.get("failed_only")),
    )
    return json_response({"started": started, "message": message}, 202 if started else 409)


def collect_status(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    return json_response({
        "collector": ctx.manager.status(),
        "runs": ctx.db.list_runs(limit=10),
    })


def export_csv_text(ctx: Context, account_id: int | None = None) -> str:
    top_n = int(ctx.cfg.get("top_n", 3))
    accounts = ctx.db.list_accounts()
    if account_id:
        accounts = [item for item in accounts if item["id"] == account_id]
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "账号", "sec_uid", "粉丝数", "粉丝采集时间", "视频ID", "标题", "发布时间",
        "点赞", "评论", "分享", "收藏", "采集时间", "视频链接",
    ])
    for account in accounts:
        follower = ctx.db.account_follower_summary(int(account["id"]))
        latest_follower = follower.get("latest") or {}
        for video in ctx.db.latest_videos(int(account["id"]), top_n):
            snap = video.get("latest") or {}
            writer.writerow([
                account.get("nickname") or "",
                account["sec_uid"],
                latest_follower.get("follower_count", ""),
                latest_follower.get("collected_at", ""),
                video["aweme_id"],
                video.get("title") or "",
                timeutil.ts_to_iso(video.get("create_time")) or "",
                snap.get("digg_count", ""),
                snap.get("comment_count", ""),
                snap.get("share_count", ""),
                snap.get("collect_count", ""),
                snap.get("collected_at", ""),
                video.get("share_url") or "",
            ])
    return "\ufeff" + buf.getvalue()


def export_csv(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    raw = (query.get("account_id") or [None])[0]
    account_id = int(raw) if raw else None
    text = export_csv_text(ctx, account_id)
    fname = f"panel-metrics-{timeutil.now():%Y%m%d-%H%M}.csv"
    return bytes_response(text.encode("utf-8"), "text/csv; charset=utf-8", fname)

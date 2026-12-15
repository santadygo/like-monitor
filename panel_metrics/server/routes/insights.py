"""分析路由：趋势、对比、亮点、报告与作品历史。"""
from __future__ import annotations

from panel_metrics.insights import highlights as highlights_mod
from panel_metrics.insights import rankings as rankings_mod
from panel_metrics.insights import reports as reports_mod
from panel_metrics.insights import build as build_insights
from panel_metrics.server.context import Context, query_int
from panel_metrics.server.responses import Response, json_response


def insights(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    hours = query_int(query, "hours", 24, low=1, high=168)
    return json_response(build_insights(ctx.db, ctx.cfg, hours=hours))


def compare(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    hours = query_int(query, "hours", 24, low=1, high=168)
    limit = query_int(query, "limit", 20, low=1, high=50)
    return json_response(rankings_mod.build(
        ctx.db, ctx.cfg, hours=hours, limit=limit, include_videos=False,
    ))


def highlights(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    return json_response(highlights_mod.build(ctx.db, ctx.cfg))


def reports(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    period = (query.get("period") or ["daily"])[0]
    return json_response(reports_mod.build(ctx.db, ctx.cfg, period=period))

"""集成路由：GitHub Actions 与告警通道。"""
from __future__ import annotations

from panel_metrics.hooks import alerts, github, seed, state_sync
from panel_metrics.server.context import Context, query_int
from panel_metrics.server.responses import Response, error_response, json_response


def github_config(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    return json_response(github.load_config(ctx.cfg))


def github_runs(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    limit = query_int(query, "limit", 8, low=1, high=20)
    try:
        return json_response(github.runs(ctx.cfg, limit=limit))
    except github.GithubConfigError as exc:
        return json_response({"configured": False, "runs": [], "message": str(exc)})


def github_seed(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    try:
        return json_response(seed.sync_seed(ctx.db))
    except seed.SeedSyncError as exc:
        return error_response(str(exc), 400)


def github_sync(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    started, message = ctx.manager.begin_sync()
    if not started:
        return error_response(message, 409)
    try:
        return json_response(state_sync.sync_from_state(ctx.db.path))
    except state_sync.RemoteSyncError as exc:
        return error_response(str(exc), 400)
    finally:
        ctx.manager.end_sync()


def github_dispatch(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    try:
        result = github.dispatch(
            ctx.cfg,
            ref=(payload.get("ref") or "").strip() or None,
            workflow=(payload.get("workflow") or "").strip() or None,
        )
    except github.GithubConfigError as exc:
        return error_response(str(exc), 400)
    return json_response(result)


def alerts_config(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    return json_response(alerts.public_status(ctx.cfg))


def alerts_test(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    result = alerts.send_test(ctx.cfg)
    return json_response(result, 200 if result.get("ok") else 400)

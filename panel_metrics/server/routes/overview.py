"""总览与系统信息路由。"""
from __future__ import annotations

from panel_metrics import config, timeutil
from panel_metrics.app_metrics import load as load_app_metrics, merge_accounts
from panel_metrics.db import Database
from panel_metrics.hooks import github
from panel_metrics.insights import health as health_mod
from panel_metrics.server.context import Context
from panel_metrics.server.responses import Response, json_response


def overview_payload(ctx: Context) -> dict:
    """面板一次拉齐：账号、采集状态、健康与分组。"""
    top_n = int(ctx.cfg.get("top_n", 3))
    accounts = ctx.db.dashboard(top_n=top_n)
    merge_accounts(accounts, load_app_metrics(ctx.cfg))
    return {
        "now": timeutil.now_iso(),
        "config": {
            "interval_minutes": ctx.cfg.get("interval_minutes", 30),
            "jitter_minutes": ctx.cfg.get("jitter_minutes", 3),
            "scheduler_enabled": bool(ctx.cfg.get("scheduler_enabled", True)),
            "collect_enabled": bool(ctx.cfg.get("collect_enabled", True)),
            "state_sync_on_start": bool(ctx.cfg.get("state_sync_on_start", False)),
            "top_n": ctx.cfg.get("top_n", 3),
            "retry_times": ctx.cfg.get("retry_times", 2),
            "retry_backoff_seconds": ctx.cfg.get("retry_backoff_seconds", 2),
            "account_gap_jitter_seconds": ctx.cfg.get("account_gap_jitter_seconds", 2),
            "profile_wait_seconds": ctx.cfg.get("profile_wait_seconds", 15),
            "profile_fallback": bool(ctx.cfg.get("profile_fallback", False)),
            "collect_mode": ctx.cfg.get("collect_mode", "auto"),
            "http_fallback_browser": bool(ctx.cfg.get("http_fallback_browser", True)),
            "http_profile_attempts": int(ctx.cfg.get("http_profile_attempts", 1)),
        },
        "cookie": config.cookie_summary(ctx.cfg),
        "xhs": {
            "cookie": config.xhs_cookie_summary(ctx.cfg),
            "stats": ctx.db.xhs_stats(),
            "collector": ctx.xhs_manager.status() if ctx.xhs_manager else None,
        },
        "github": {"source": github.pat_status(ctx.cfg).get("source") or "none"},
        "collector": ctx.manager.status(),
        "stats": ctx.db.stats(),
        "groups": ctx.db.groups(),
        "accounts": accounts,
        "health": health_mod.build(ctx.db, ctx.cfg, accounts),
    }


def get_overview(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    return json_response(overview_payload(ctx))


def get_system(ctx: Context, params: dict, query: dict, payload: dict) -> Response:
    return json_response({
        "now": timeutil.now_iso(),
        "chrome_version": config.detect_chrome_version(),
        "user_agent": config.chrome_ua(),
        "profile_fallback": bool(ctx.cfg.get("profile_fallback", False)),
    })

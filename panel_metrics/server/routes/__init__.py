"""API 路由表：(方法, 路径正则, 处理函数) 集中注册。

处理函数签名统一为 handler(ctx, params, query, payload) -> Response。
"""
from __future__ import annotations

import re

from panel_metrics.server.routes import accounts, insights, integrations, jobs, overview, xhs

ROUTES = [
    # 总览
    ("GET", r"^/api/overview$", overview.get_overview),
    ("GET", r"^/api/system$", overview.get_system),
    # 分析
    ("GET", r"^/api/insights$", insights.insights),
    ("GET", r"^/api/compare$", insights.compare),
    ("GET", r"^/api/highlights$", insights.highlights),
    ("GET", r"^/api/reports$", insights.reports),
    # 账号
    ("GET", r"^/api/accounts/(\d+)/followers$", accounts.get_followers),
    ("GET", r"^/api/accounts/(\d+)/videos$", accounts.get_account_videos),
    ("GET", r"^/api/videos/([0-9A-Za-z_-]+)/snapshots$", accounts.get_video_snapshots),
    ("POST", r"^/api/accounts/search$", accounts.search),
    ("POST", r"^/api/accounts$", accounts.create),
    ("PATCH", r"^/api/accounts/(\d+)$", accounts.update),
    ("DELETE", r"^/api/accounts/(\d+)$", accounts.delete),
    # 采集任务
    ("POST", r"^/api/jobs/collect$", jobs.start_collect),
    ("GET", r"^/api/jobs/status$", jobs.collect_status),
    ("GET", r"^/api/export\.csv$", jobs.export_csv),
    # 小红书账号
    ("GET", r"^/api/xhs/accounts$", xhs.list_accounts),
    ("POST", r"^/api/xhs/accounts$", xhs.create_account),
    ("GET", r"^/api/xhs/cover$", xhs.cover_image),
    ("PATCH", r"^/api/xhs/accounts/(\d+)$", xhs.update_account),
    ("DELETE", r"^/api/xhs/accounts/(\d+)$", xhs.delete_account),
    ("GET", r"^/api/xhs/accounts/(\d+)/notes$", xhs.account_notes),
    ("GET", r"^/api/xhs/accounts/(\d+)/snapshots$", xhs.account_snapshots),
    ("GET", r"^/api/xhs/notes$", xhs.list_notes),
    ("GET", r"^/api/xhs/notes/([0-9a-fA-F]{24})/snapshots$", xhs.note_snapshots),
    ("POST", r"^/api/xhs/jobs/collect$", xhs.start_collect),
    ("GET", r"^/api/xhs/jobs/status$", xhs.collect_status),
    ("GET", r"^/api/xhs/export\.csv$", xhs.export_csv),
    # 集成
    ("GET", r"^/api/integrations/github$", integrations.github_config),
    ("GET", r"^/api/integrations/github/runs$", integrations.github_runs),
    ("POST", r"^/api/integrations/github/seed$", integrations.github_seed),
    ("POST", r"^/api/integrations/github/sync$", integrations.github_sync),
    ("POST", r"^/api/integrations/github/dispatch$", integrations.github_dispatch),
    ("GET", r"^/api/integrations/alerts$", integrations.alerts_config),
    ("POST", r"^/api/integrations/alerts/test$", integrations.alerts_test),
]


def match(method: str, path: str):
    """按注册顺序匹配路由，返回 (handler, 参数字典) 或 None。"""
    for route_method, pattern, handler in ROUTES:
        if route_method != method:
            continue
        matched = re.fullmatch(pattern, path)
        if not matched:
            continue
        groups = matched.groups()
        if len(groups) == 1:
            params = {"id": groups[0]}
        else:
            params = {str(index): value for index, value in enumerate(groups)}
        return handler, params
    return None

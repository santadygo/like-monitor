"""日报 / 周报：复用分时与排行聚合，生成可复制的 Markdown 简报。"""
from __future__ import annotations

from datetime import datetime, timedelta

from panel_metrics import timeutil
from panel_metrics.db import Database
from panel_metrics.insights import anomalies as anomalies_mod
from panel_metrics.insights import rankings as rankings_mod
from panel_metrics.insights import timeline as timeline_mod
from panel_metrics.insights.metrics import METRICS


def _compact(value: int | float | None) -> str:
    if value is None:
        return "—"
    value = int(value)
    if abs(value) >= 100_000_000:
        return f"{value / 100_000_000:.1f} 亿"
    if abs(value) >= 10_000:
        return f"{value / 10_000:.1f} 万"
    return f"{value:,}"


def _pct(current: int, previous: int) -> str:
    if not previous:
        return "—"
    return f"{(current - previous) / previous:+.1%}"


def _section(title: str, items: list[str]) -> list[str]:
    return [f"## {title}", "", *(items or ["暂无可展示内容。"]), ""]


def build(db: Database, cfg: dict, period: str = "daily",
          now: datetime | None = None) -> dict:
    period = "weekly" if str(period).lower() in ("weekly", "week", "7d") else "daily"
    hours = 168 if period == "weekly" else 24
    label = "周报" if period == "weekly" else "日报"
    now = (now or timeutil.now()).astimezone(timeutil.CST)

    def window(window_now: datetime):
        timeline = timeline_mod.build_timeline(db, window_now, hours)
        return timeline, anomalies_mod.detect(db, cfg, window_now, top_n=int(cfg.get("top_n", 3)))

    current_timeline, current_anomalies = window(now)
    previous_timeline, _ = window(now - timedelta(hours=hours))
    current_rank = rankings_mod.build(db, cfg, hours=hours, limit=20, now=now)
    previous_rank = rankings_mod.build(db, cfg, hours=hours, limit=1000, now=now - timedelta(hours=hours))

    current_summary = current_timeline.get("summary") or {}
    previous_summary = previous_timeline.get("summary") or {}
    interaction_keys = ("digg_delta", "comment_delta", "share_delta", "collect_delta")
    interactions = sum(int(current_summary.get(key, 0)) for key in interaction_keys)
    previous_interactions = sum(int(previous_summary.get(key, 0)) for key in interaction_keys)
    follower_delta = int(current_summary.get("follower_delta", 0))
    previous_follower_delta = int(previous_summary.get("follower_delta", 0))

    top_videos = (current_rank.get("videos") or [])[:5]
    top_accounts = (current_rank.get("accounts") or [])[:8]
    rank_summary = current_rank.get("summary") or {}
    rank_stale = int(rank_summary.get("stale", 0))
    critical = [item for item in current_anomalies if item.get("severity") == "critical"]

    headline = (
        f"{label}新增互动 {_compact(interactions)}，较上一窗口 {_pct(interactions, previous_interactions)}；"
        f"粉丝净增 {follower_delta:+,}，异常 {len(current_anomalies)} 个。"
    )
    lines = [
        f"# panel-metrics {label}",
        "",
        f"- 生成时间：{now.isoformat(timespec='seconds')}",
        f"- 统计窗口：近 {hours} 小时",
        f"- 概览：{headline}",
        "",
    ]
    lines += _section("总览", [
        f"- 新增互动：{_compact(interactions)}（上一窗口 {_compact(previous_interactions)}，{_pct(interactions, previous_interactions)}）",
        f"- 新增点赞：{_compact(current_summary.get('digg_delta', 0))}（上一窗口 {_compact(previous_summary.get('digg_delta', 0))}）",
        f"- 粉丝净增：{follower_delta:+,}（上一窗口 {previous_follower_delta:+,}）",
        f"- 异常：{len(current_anomalies)} 个，其中严重 {len(critical)} 个",
        f"- 作品排行：{rank_summary.get('ranked', 0)} 条入榜，{rank_stale} 条快照断档（实际跨度超出窗口 25%）",
    ])
    lines += _section("作品表现 Top 5", [
        f"{index + 1}. {item.get('title') or '（无标题）'} · {item.get('account_name') or '—'} · "
        f"点赞 +{_compact(item.get('digg_count_delta'))} · 互动 {_compact(item.get('interactions'))}"
        for index, item in enumerate(top_videos)
    ])
    lines += _section("账号表现", [
        f"- {item.get('nickname')}: 新增互动 {_compact(item.get('interactions'))}，"
        f"新增点赞 {_compact(item.get('digg_delta'))}，粉丝 {_compact(item.get('follower_count'))}"
        for item in top_accounts
    ])
    lines += _section("需要关注", [
        f"- [{item.get('severity')}] {item.get('title')}: {item.get('detail')}"
        for item in current_anomalies[:10]
    ])
    if (previous_rank.get("summary") or {}).get("ranked") and not top_videos:
        lines.append("上一窗口有可比数据，但当前窗口尚无作品增量，优先检查采集是否断档。")

    return {
        "period": period,
        "label": label,
        "hours": hours,
        "generated_at": now.isoformat(timespec="seconds"),
        "headline": headline,
        "summary": {
            "interactions": interactions,
            "previous_interactions": previous_interactions,
            "interaction_change": _pct(interactions, previous_interactions),
            "digg_delta": int(current_summary.get("digg_delta", 0)),
            "follower_delta": follower_delta,
            "previous_follower_delta": previous_follower_delta,
            "anomalies": len(current_anomalies),
            "critical": len(critical),
            "ranking_stale": rank_stale,
        },
        "videos": (current_rank.get("videos") or [])[:10],
        "accounts": top_accounts,
        "anomalies": current_anomalies[:10],
        "markdown": "\n".join(lines).strip() + "\n",
        "metrics": [dict(metric) for metric in METRICS],
    }

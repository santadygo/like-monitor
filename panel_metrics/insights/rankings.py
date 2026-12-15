"""作品表现排行与账号横向对比。

统计范围：每个账号始终保留最新 top_n 条作品；被挤出前 top_n 的旧作只在
新作品发布后的宽限期内继续参与统计，之后退出排行和账号汇总。
负增量在排行中截零；粉丝跨来源不计算增量。
"""
from __future__ import annotations

import statistics
from contextlib import closing
from datetime import datetime, timedelta

from panel_metrics import timeutil
from panel_metrics.db import FOLLOWER_EXACT_SOURCE, Database
from panel_metrics.insights.metrics import METRIC_COLUMNS, VIDEO_METRICS

LABELS = {metric["column"]: metric["label"] for metric in VIDEO_METRICS}


def _follower_snapshot(db: Database, account_id: int) -> dict | None:
    with closing(db.connect()) as conn:
        row = conn.execute(
            "SELECT * FROM account_snapshots WHERE account_id=? AND source=? "
            "ORDER BY collected_at DESC, id DESC LIMIT 1",
            (account_id, FOLLOWER_EXACT_SOURCE),
        ).fetchone()
        if row:
            return dict(row)
        row = conn.execute(
            "SELECT * FROM account_snapshots WHERE account_id=? "
            "ORDER BY collected_at DESC, id DESC LIMIT 1",
            (account_id,),
        ).fetchone()
        return dict(row) if row else None


def _follower_delta(db: Database, account_id: int,
                    start: datetime, now: datetime) -> tuple[int | None, str]:
    rows = db.account_snapshots(account_id, limit=None)
    baseline = latest = None
    for row in rows:
        at = timeutil.parse(row.get("collected_at"))
        if not at:
            continue
        if at <= start:
            baseline = row
        if at <= now:
            latest = row
    if baseline is None or latest is None or baseline["id"] == latest["id"]:
        return None, ""
    if str(latest.get("source") or "") != str(baseline.get("source") or ""):
        return None, "口径切换"
    return (
        int(latest.get("follower_count") or 0) - int(baseline.get("follower_count") or 0),
        str(latest.get("source") or ""),
    )


def _scoped_videos(videos: list[dict], top_n: int, grace_hours: int,
                   now: datetime) -> list[dict]:
    grouped: dict[int, list[dict]] = {}
    for video in videos:
        grouped.setdefault(int(video["account_id"]), []).append(video)
    scoped: list[dict] = []
    for items in grouped.values():
        for index, video in enumerate(items):
            if index < top_n:
                scoped.append(video)
                continue
            displacing = items[index - top_n]
            published = timeutil.epoch(displacing.get("create_time"))
            if published and (now - published) < timedelta(hours=grace_hours):
                scoped.append(video)
    return scoped


def build(db: Database, cfg: dict, hours: int = 24, limit: int = 20,
          now: datetime | None = None, include_videos: bool = True) -> dict:
    hours = max(1, min(168, int(hours or 24)))
    limit = max(1, min(50, int(limit or 20)))
    now = (now or timeutil.now()).astimezone(timeutil.CST)
    start = now - timedelta(hours=hours)
    top_n = max(1, int(cfg.get("top_n", 3) or 3))
    grace_hours = max(0, int(cfg.get("video_stats_grace_hours", 24) or 0))

    accounts = db.list_accounts()
    videos = db.videos()
    scoped = _scoped_videos(videos, top_n, grace_hours, now)

    follower_info = {}
    for account in accounts:
        snap = _follower_snapshot(db, int(account["id"]))
        follower_info[int(account["id"])] = {
            "count": int(snap["follower_count"]) if snap and snap["follower_count"] is not None else None,
            "source": str(snap.get("source") or "") if snap else "",
        }

    nickname_by_id = {int(a["id"]): (a.get("nickname") or "") for a in accounts}
    deltas: list[dict] = []
    for video in scoped:
        rows = db.video_snapshots(str(video["aweme_id"]), limit=None)
        if len(rows) < 2:
            continue
        baseline = None
        for row in rows:
            at = timeutil.parse(row.get("collected_at"))
            if at and at <= start:
                baseline = row
            elif at and at > start:
                break
        latest = rows[-1]
        if baseline is None or baseline["id"] == latest["id"]:
            continue
        latest_at = timeutil.parse(latest.get("collected_at"))
        baseline_at = timeutil.parse(baseline.get("collected_at"))
        if not latest_at or not baseline_at:
            continue
        span = (latest_at - baseline_at).total_seconds() / 3600
        if span <= 0:
            continue
        item = {
            "aweme_id": video["aweme_id"],
            "account_id": int(video["account_id"]),
            "account_name": nickname_by_id.get(int(video["account_id"]), ""),
            "title": video.get("title") or "（无标题）",
            "create_time": video.get("create_time"),
            "share_url": video.get("share_url")
            or f"https://www.douyin.com/video/{video['aweme_id']}",
            "span_hours": round(span, 1),
            "span_stale": span < hours * 0.75 or span > hours * 1.25,
            "latest_at": latest.get("collected_at"),
            "baseline_at": baseline.get("collected_at"),
        }
        for column in METRIC_COLUMNS:
            item[f"{column}_delta"] = int(latest.get(column) or 0) - int(baseline.get(column) or 0)
            item[column] = int(latest.get(column) or 0)
            item[f"{column}_baseline"] = int(baseline.get(column) or 0)
        item["interactions"] = sum(max(0, item[f"{column}_delta"]) for column in METRIC_COLUMNS)
        follower = follower_info.get(item["account_id"], {})
        count = follower.get("count")
        item["follower_count"] = count
        item["follower_source"] = follower.get("source") or ""
        item["engagement_rate"] = round(item["interactions"] / count * 100, 3) if count else None
        item["interactions_per_10k"] = round(item["interactions"] / count * 10000, 1) if count else None
        deltas.append(item)

    by_account: dict[int, list[dict]] = {}
    for item in deltas:
        by_account.setdefault(item["account_id"], []).append(item)
    for items in by_account.values():
        diggs = [max(0, entry["digg_count_delta"]) for entry in items]
        if diggs:
            median = float(statistics.median(diggs))
            for entry in items:
                entry["account_median_digg"] = median
                entry["lift"] = round(entry["digg_count_delta"] / median, 2) if median else None

    ranked = sorted(
        deltas,
        key=lambda entry: (entry.get("interactions") or 0, entry.get("digg_count_delta") or 0),
        reverse=True,
    )[:limit]

    account_rows = []
    for account in accounts:
        account_id = int(account["id"])
        items = by_account.get(account_id, [])
        follower = follower_info.get(account_id, {})
        follower_delta, follower_source = _follower_delta(db, account_id, start, now)
        interactions = sum(entry["interactions"] for entry in items)
        account_rows.append({
            "id": account_id,
            "nickname": account.get("nickname") or "待采集账号",
            "group_name": account.get("group_name") or "",
            "tags": account.get("tags") or "",
            "enabled": int(account.get("enabled") or 0),
            "follower_count": follower.get("count"),
            "follower_source": follower.get("source") or "",
            "follower_delta": follower_delta,
            "follower_delta_source": follower_source,
            "videos": len(items),
            "interactions": interactions,
            "interactions_per_10k": (
                round(interactions / follower["count"] * 10000, 1)
                if follower.get("count") else None
            ),
            "digg_delta": sum(max(0, entry["digg_count_delta"]) for entry in items),
            "last_collected_at": account.get("last_collected_at"),
        })
    account_rows.sort(key=lambda row: (row["interactions"], row["digg_delta"]), reverse=True)

    payload = {
        "generated_at": now.isoformat(timespec="seconds"),
        "window_hours": hours,
        "start": start.isoformat(timespec="seconds"),
        "end": now.isoformat(timespec="seconds"),
        "stats_scope": {"top_n": top_n, "retired_grace_hours": grace_hours},
        "metrics": [
            {"key": f"{metric['column']}_delta", "column": metric["column"], "label": metric["label"]}
            for metric in VIDEO_METRICS
        ],
        "accounts": account_rows,
        "summary": {
            "videos": len(deltas),
            "ranked": len(ranked),
            "accounts": len(account_rows),
            "interactions": sum(entry["interactions"] for entry in deltas),
            "digg_delta": sum(max(0, entry["digg_count_delta"]) for entry in deltas),
            "stale": sum(1 for entry in deltas if entry["span_stale"]),
            "valid": sum(1 for entry in deltas if not entry["span_stale"]),
        },
    }
    if include_videos:
        payload["videos"] = ranked
    return payload

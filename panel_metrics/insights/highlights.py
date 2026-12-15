"""新作品、增长爆发和账号相对表现。

口径：
- 互动 = 点赞 + 评论 + 分享 + 收藏的净增，负值不计入；
- 第三方账号播放量不可见，不计算基于播放量的互动率；
- 爆发 = 相对账号自身作品中位数 ≥ 1.5 倍且新增互动 ≥ 10。
"""
from __future__ import annotations

import statistics
from datetime import datetime, timedelta

from panel_metrics import timeutil
from panel_metrics.db import Database
from panel_metrics.insights.metrics import METRIC_COLUMNS

NEW_VIDEO_WINDOW_HOURS = 72


def _delta(snaps: list[dict], now: datetime, hours: int) -> tuple[int, float, int]:
    """返回 (窗口互动增量, 实际跨度小时, 最新互动总量)。"""
    if len(snaps) < 2:
        return 0, 0.0, 0
    latest = snaps[-1]
    latest_at = timeutil.parse(latest.get("collected_at"))
    if not latest_at:
        return 0, 0.0, 0
    cutoff = latest_at - timedelta(hours=hours)
    baseline = None
    for snap in snaps:
        at = timeutil.parse(snap.get("collected_at"))
        if at and at <= cutoff:
            baseline = snap
        elif at and at > cutoff:
            break
    if baseline is None:
        baseline = snaps[0]
    base_at = timeutil.parse(baseline.get("collected_at"))
    if not base_at:
        return 0, 0.0, 0
    span = max(0.0, (latest_at - base_at).total_seconds() / 3600)
    delta = sum(
        max(0, int(latest.get(key) or 0) - int(baseline.get(key) or 0))
        for key in METRIC_COLUMNS
    )
    total = sum(int(latest.get(key) or 0) for key in METRIC_COLUMNS)
    return delta, span, total


def _item(row: dict, account: dict, median: float) -> dict:
    delta24 = int(row["_delta24"])
    return {
        "aweme_id": row["aweme_id"],
        "account_id": int(row["account_id"]),
        "account_name": account.get("nickname") or row.get("account_name") or "",
        "title": row.get("title") or "（无标题）",
        "share_url": row.get("share_url") or f"https://www.douyin.com/video/{row['aweme_id']}",
        "create_time": row.get("create_time"),
        "first_seen_at": row.get("first_seen_at"),
        "interactions_24h": delta24,
        "interactions_total": int(row["_total"]),
        "span_hours": round(float(row["_span24"]), 1),
        "account_median_24h": median,
        "lift": round(delta24 / median, 2) if median else None,
    }


def build(db: Database, cfg: dict, now: datetime | None = None) -> dict:
    now = (now or timeutil.now()).astimezone(timeutil.CST)
    top_n = max(1, int(cfg.get("top_n", 3) or 3))
    new_window_hours = max(1, int(cfg.get("new_video_window_hours", NEW_VIDEO_WINDOW_HOURS)))
    new_since = now - timedelta(hours=new_window_hours)
    publish_since = now - timedelta(hours=max(24, new_window_hours * 2))

    accounts = db.list_accounts()
    all_videos = db.videos()
    snaps_by_video = {
        int(video["id"]): db.video_snapshots(str(video["aweme_id"]), limit=None)
        for video in all_videos
    }
    follower_by_account = {}
    for account in accounts:
        summary = db.account_follower_summary(int(account["id"]))
        latest = summary.get("latest") or {}
        follower_by_account[int(account["id"])] = {
            "count": int(latest["follower_count"]) if latest.get("follower_count") is not None else None,
            "source": str(latest.get("source") or ""),
        }

    grouped: dict[int, list[dict]] = {}
    for video in all_videos:
        grouped.setdefault(int(video["account_id"]), []).append(video)

    video_rows = []
    account_median: dict[int, float] = {}
    for account_id, videos in grouped.items():
        deltas_24 = []
        for video in videos[:top_n]:
            snaps = snaps_by_video.get(int(video["id"]), [])
            delta24, span24, total = _delta(snaps, now, 24)
            deltas_24.append(delta24)
            video_rows.append({
                **video,
                "_delta24": delta24,
                "_span24": span24,
                "_total": total,
            })
        account_median[account_id] = float(statistics.median(deltas_24)) if deltas_24 else 0.0

    account_rows = []
    for account in accounts:
        account_id = int(account["id"])
        items = [row for row in video_rows if int(row["account_id"]) == account_id]
        follower = follower_by_account.get(account_id, {})
        count = follower.get("count")
        interactions_24 = sum(row["_delta24"] for row in items)
        interactions_7d = sum(
            _delta(snaps_by_video.get(int(video["id"]), []), now, 168)[0]
            for video in grouped.get(account_id, [])
        )
        median = account_median.get(account_id, 0.0)
        account_rows.append({
            "id": account_id,
            "nickname": account.get("nickname") or "待采集账号",
            "enabled": int(account.get("enabled") or 0),
            "group_name": account.get("group_name") or "",
            "tags": account.get("tags") or "",
            "follower_count": count,
            "follower_source": follower.get("source") or "",
            "interactions_24h": interactions_24,
            "interactions_7d": interactions_7d,
            "interactions_per_10k": round(interactions_24 / count * 10000, 1) if count else None,
            "median_24h": median,
            "top_lift": max(
                (round(row["_delta24"] / median, 2) for row in items),
                default=None,
            ) if median else None,
        })

    new_videos = []
    for row in video_rows:
        first_seen = timeutil.parse(row.get("first_seen_at"))
        published = timeutil.epoch(row.get("create_time"))
        if not first_seen or not published:
            continue
        if first_seen < new_since or published < publish_since:
            continue
        account = next((a for a in accounts if int(a["id"]) == int(row["account_id"])), {})
        new_videos.append(_item(row, account, account_median.get(int(row["account_id"]), 0)))
    new_videos.sort(
        key=lambda item: (timeutil.parse(item["first_seen_at"]) or now), reverse=True
    )

    breakouts = []
    for row in video_rows:
        median = account_median.get(int(row["account_id"]), 0.0)
        delta24 = int(row["_delta24"])
        if delta24 < 10:
            continue
        if median and delta24 < median * 1.5:
            continue
        account = next((a for a in accounts if int(a["id"]) == int(row["account_id"])), {})
        breakouts.append(_item(row, account, median))
    breakouts.sort(
        key=lambda item: (item.get("interactions_24h") or 0, item.get("lift") or 0), reverse=True
    )

    return {
        "generated_at": now.isoformat(timespec="seconds"),
        "window_hours": 24,
        "new_window_hours": new_window_hours,
        "accounts": sorted(
            account_rows,
            key=lambda row: (row["interactions_24h"], row["interactions_7d"]),
            reverse=True,
        ),
        "new_videos": new_videos[:30],
        "breakouts": breakouts[:20],
    }

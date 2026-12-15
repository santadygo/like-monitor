"""分时聚合：按小时汇总互动增量与粉丝净增。

口径说明：
- 作品指标是累计值，分时增量 = 相邻两次快照的差值，归到后一次快照所在小时；
- 新作品第一次入库没有基线，不计增量，避免把「新增一条作品」误算成互动暴涨；
- 粉丝只累计同一数据源的精确值；来源切换与异常跳变单独生成信号。
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

from panel_metrics import timeutil
from panel_metrics.db import Database
from panel_metrics.insights.metrics import METRICS, VIDEO_METRICS


def _hour_start(value: datetime) -> datetime:
    return value.replace(minute=0, second=0, microsecond=0)


def _bucket_index(dt: datetime, start: datetime, hours: int) -> int | None:
    if dt < start:
        return None
    delta = int((_hour_start(dt) - start).total_seconds() // 3600)
    return delta if 0 <= delta < hours else None


def _empty_timeline(now: datetime, hours: int) -> dict:
    end = _hour_start(now)
    start = end - timedelta(hours=hours - 1)
    buckets = [start + timedelta(hours=index) for index in range(hours)]
    return {
        "start": start.isoformat(timespec="seconds"),
        "end": end.isoformat(timespec="seconds"),
        "hours": hours,
        "labels": [bucket.strftime("%H:00") for bucket in buckets],
        "times": [bucket.isoformat(timespec="seconds") for bucket in buckets],
        "series": {metric["key"]: [0 for _ in range(hours)] for metric in METRICS},
        "metrics": [dict(metric) for metric in METRICS],
    }


def build_timeline(db: Database, now: datetime, hours: int = 24) -> dict:
    """按小时汇总近 N 小时的互动/粉丝变化，并附账号级拆分。"""
    timeline = _empty_timeline(now, hours)
    start = timeutil.parse(timeline["start"])
    assert start is not None
    metric_keys = [metric["key"] for metric in METRICS]

    accounts: dict[int, dict] = {}
    with closing(db.connect()) as conn:
        for row in conn.execute(
            "SELECT id, nickname, group_name, enabled FROM accounts ORDER BY id ASC"
        ).fetchall():
            account_id = int(row["id"])
            accounts[account_id] = {
                "id": account_id,
                "nickname": row["nickname"] or "待采集账号",
                "group_name": row["group_name"] or "",
                "enabled": int(row["enabled"] or 0),
                "series": {key: [0 for _ in range(hours)] for key in metric_keys},
            }

        # 作品快照：只取窗口内数据 + 每条作品窗口前最后一条基线。
        previous_by_video: dict[int, sqlite3.Row] = {}
        video_times: list[datetime] = []
        start_iso = start.isoformat(timespec="seconds")
        now_iso = now.isoformat(timespec="seconds")
        video_rows = conn.execute(
            """
            WITH window AS (
                SELECT s.id, s.video_id, v.account_id, s.collected_at,
                       s.digg_count, s.comment_count, s.share_count, s.collect_count
                FROM snapshots s
                JOIN videos v ON v.id = s.video_id
                WHERE s.collected_at >= ? AND s.collected_at <= ?
            ),
            baseline AS (
                SELECT id, video_id, account_id, collected_at,
                       digg_count, comment_count, share_count, collect_count
                FROM (
                    SELECT s.id, s.video_id, v.account_id, s.collected_at,
                           s.digg_count, s.comment_count, s.share_count, s.collect_count,
                           ROW_NUMBER() OVER (
                               PARTITION BY s.video_id
                               ORDER BY s.collected_at DESC, s.id DESC
                           ) AS rn
                    FROM snapshots s
                    JOIN videos v ON v.id = s.video_id
                    WHERE s.collected_at < ?
                      AND EXISTS (SELECT 1 FROM window w WHERE w.video_id = s.video_id)
                ) WHERE rn = 1
            )
            SELECT * FROM baseline
            UNION ALL
            SELECT * FROM window
            ORDER BY video_id ASC, collected_at ASC, id ASC
            """,
            (start_iso, now_iso, start_iso),
        ).fetchall()
        for row in video_rows:
            current_dt = timeutil.parse(row["collected_at"])
            if current_dt is None:
                continue
            account_id = int(row["account_id"])
            prev = previous_by_video.get(int(row["video_id"]))
            if start <= current_dt <= now:
                video_times.append(current_dt)
                if prev is not None:
                    idx = _bucket_index(current_dt, start, hours)
                    if idx is not None:
                        for metric in VIDEO_METRICS:
                            delta = int(row[metric["column"]] or 0) - int(prev[metric["column"]] or 0)
                            timeline["series"][metric["key"]][idx] += delta
                            account = accounts.get(account_id)
                            if account:
                                account["series"][metric["key"]][idx] += delta
            previous_by_video[int(row["video_id"])] = row

        # 粉丝快照：同样只取窗口内数据 + 每个账号窗口前最后一条基线。
        previous_by_account: dict[int, sqlite3.Row] = {}
        account_times: list[datetime] = []
        follower_jumps = 0
        follower_switches = 0
        account_rows = conn.execute(
            """
            WITH window AS (
                SELECT id, account_id, collected_at, follower_count, source
                FROM account_snapshots
                WHERE collected_at >= ? AND collected_at <= ?
            ),
            baseline AS (
                SELECT id, account_id, collected_at, follower_count, source
                FROM (
                    SELECT a.id, a.account_id, a.collected_at, a.follower_count, a.source,
                           ROW_NUMBER() OVER (
                               PARTITION BY a.account_id
                               ORDER BY a.collected_at DESC, a.id DESC
                           ) AS rn
                    FROM account_snapshots a
                    WHERE a.collected_at < ?
                      AND EXISTS (SELECT 1 FROM window w WHERE w.account_id = a.account_id)
                ) WHERE rn = 1
            )
            SELECT * FROM baseline
            UNION ALL
            SELECT * FROM window
            ORDER BY account_id ASC, collected_at ASC, id ASC
            """,
            (start_iso, now_iso, start_iso),
        ).fetchall()
        for row in account_rows:
            current_dt = timeutil.parse(row["collected_at"])
            if current_dt is None:
                continue
            account_id = int(row["account_id"])
            prev = previous_by_account.get(account_id)
            if start <= current_dt <= now:
                account_times.append(current_dt)
                if prev is not None:
                    idx = _bucket_index(current_dt, start, hours)
                    if idx is not None:
                        previous_value = int(prev["follower_count"] or 0)
                        delta = int(row["follower_count"] or 0) - previous_value
                        previous_source = str(prev["source"] or "douyin_web")
                        current_source = str(row["source"] or "douyin_web")
                        accepted = 0
                        if current_source != previous_source:
                            # 精确接口与兜底接口口径不同，禁止拼成一条趋势。
                            follower_switches += 1
                        elif current_source == "douyin_web":
                            # 超过 5% 的跳变不进分时图，只作为数据异常提示。
                            if abs(delta) <= max(10_000, int(previous_value * 0.05)):
                                accepted = delta
                            else:
                                follower_jumps += 1
                        else:
                            follower_jumps += 1
                        if accepted:
                            timeline["series"]["follower_delta"][idx] += accepted
                            account = accounts.get(account_id)
                            if account:
                                account["series"]["follower_delta"][idx] += accepted
            previous_by_account[account_id] = row

    for account in accounts.values():
        totals = {key: int(sum(account["series"][key])) for key in metric_keys}
        account["totals"] = totals
        account["interactions"] = sum(
            totals[key] for key in ("digg_delta", "comment_delta", "share_delta", "collect_delta")
        )

    latest = max(video_times + account_times, default=None)
    timeline["accounts"] = list(accounts.values())
    timeline["summary"] = {
        "window_hours": hours,
        **{metric["key"]: int(sum(timeline["series"][metric["key"]])) for metric in METRICS},
        "video_snapshots": len(video_times),
        "account_snapshots": len(account_times),
        "follower_jumps": follower_jumps,
        "follower_source_switches": follower_switches,
        "last_snapshot_at": latest.isoformat(timespec="seconds") if latest else None,
    }
    return timeline

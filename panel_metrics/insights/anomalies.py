"""异常识别：采集失败、数据断档、掉粉、指标回退、互动突增等。

只读计算，不修改数据库；输出按严重程度排序的异常账本。
"""
from __future__ import annotations

import statistics
from contextlib import closing
from datetime import datetime, timedelta

from panel_metrics import timeutil
from panel_metrics.db import Database
from panel_metrics.insights.metrics import VIDEO_METRICS
from panel_metrics.redact import redact

SEVERITY_ORDER = {"critical": 0, "warning": 1, "info": 2}


def _recent_deltas(snaps: list[dict], column: str) -> list[int]:
    values = [int(snap[column] or 0) for snap in snaps]
    return [values[index] - values[index - 1] for index in range(1, len(values))]


def _latest_videos(db: Database, top_n: int) -> list[dict]:
    grouped: dict[int, list[dict]] = {}
    for video in db.videos():
        grouped.setdefault(int(video["account_id"]), []).append(video)
    selected: list[dict] = []
    for items in grouped.values():
        selected.extend(items[:top_n])
    return selected


def detect(db: Database, cfg: dict, now: datetime, top_n: int = 3) -> list[dict]:
    interval = max(1, int(cfg.get("interval_minutes", 30)))
    gap_minutes = max(interval * 2.5, interval + 10)
    anomalies: list[dict] = []

    latest_run = (db.list_runs(limit=1) or [None])[0]
    latest_run_time = (
        timeutil.parse(latest_run.get("finished_at") or latest_run.get("started_at"))
        if latest_run else None
    )
    global_stale = bool(
        latest_run
        and latest_run["status"] not in ("error", "partial", "running")
        and latest_run_time
        and (now - latest_run_time) > timedelta(minutes=gap_minutes)
    )
    stale_accounts = 0

    accounts = db.list_accounts()
    with closing(db.connect()) as conn:
        for account in accounts:
            account_id = int(account["id"])
            name = account["nickname"] or "待采集账号"
            last_collected = timeutil.parse(account.get("last_collected_at"))

            if account.get("last_status") == "error":
                anomalies.append({
                    "id": f"account:{account_id}:collect_failed",
                    "type": "collect_failed",
                    "severity": "critical",
                    "title": "账号采集失败",
                    "detail": f"{name}：{redact(account.get('last_error') or '最近一次采集失败')}",
                    "account_id": account_id,
                    "account_name": name,
                    "at": account.get("last_collected_at"),
                })
            elif last_collected and (now - last_collected) > timedelta(minutes=gap_minutes):
                stale_accounts += 1
                if not global_stale:
                    anomalies.append({
                        "id": f"account:{account_id}:collect_gap",
                        "type": "collect_gap",
                        "severity": "warning",
                        "title": "账号数据断档",
                        "detail": f"{name}：最近一次采集距今超过 {int(gap_minutes)} 分钟",
                        "account_id": account_id,
                        "account_name": name,
                        "at": account.get("last_collected_at"),
                    })

            follower_rows = [dict(row) for row in conn.execute(
                "SELECT * FROM account_snapshots WHERE account_id=? "
                "ORDER BY collected_at DESC, id DESC LIMIT 2",
                (account_id,),
            ).fetchall()]
            if len(follower_rows) >= 2:
                anomalies.extend(_follower_anomalies(follower_rows, account_id, name))

    for video in _latest_videos(db, max(1, int(top_n))):
        snaps = db.video_snapshots(str(video["aweme_id"]), limit=None)
        if len(snaps) < 2:
            continue
        latest, previous = snaps[-1], snaps[-2]
        account_name = next(
            (a["nickname"] for a in accounts if int(a["id"]) == int(video["account_id"])), ""
        )
        video_title = redact(video.get("title") or "无标题", 48)
        anomalies.extend(_video_anomalies(
            video, latest, previous, snaps, account_name, video_title
        ))

    if latest_run:
        anomalies.extend(_run_anomalies(latest_run, global_stale, stale_accounts, gap_minutes))

    anomalies.sort(key=lambda item: (
        SEVERITY_ORDER.get(item.get("severity"), 3),
        -(timeutil.parse(item.get("at")) or datetime.min.replace(tzinfo=timeutil.CST)).timestamp(),
    ))
    return anomalies


def _follower_anomalies(rows: list[dict], account_id: int, name: str) -> list[dict]:
    latest, previous = rows[0], rows[1]
    latest_value = int(latest.get("follower_count") or 0)
    previous_value = int(previous.get("follower_count") or 0)
    latest_source = str(latest.get("source") or "douyin_web")
    previous_source = str(previous.get("source") or "douyin_web")
    diff = latest_value - previous_value
    threshold = max(500, int(latest_value * 0.003))
    jump_threshold = max(10_000, int(previous_value * 0.05))
    at = latest.get("collected_at")
    base = {
        "account_id": account_id,
        "account_name": name,
        "at": at,
        "metric": "follower_count",
        "value": latest_value,
        "baseline": previous_value,
    }

    if latest_source != previous_source:
        if abs(diff) >= jump_threshold:
            return [{
                "id": f"account:{account_id}:follower_source_switch",
                "type": "follower_source_switch",
                "severity": "info",
                "title": "粉丝数据源切换",
                "detail": (
                    f"{name}：{previous_value:,}（{previous_source}） → "
                    f"{latest_value:,}（{latest_source}），口径不同，已从趋势隔离"
                ),
                **base,
            }]
        return []

    if abs(diff) >= jump_threshold:
        return [{
            "id": f"account:{account_id}:follower_jump",
            "type": "follower_jump",
            "severity": "critical" if diff < 0 else "warning",
            "title": "粉丝数据跳变",
            "detail": (
                f"{name}：{previous_value:,} → {latest_value:,}，"
                f"变化 {diff:+,}，超过 5% 阈值（疑似接口口径跳变）"
            ),
            **base,
        }]
    if diff < 0 and abs(diff) >= threshold:
        ratio = abs(diff) / max(1, previous_value)
        return [{
            "id": f"account:{account_id}:follower_drop",
            "type": "follower_drop",
            "severity": "critical" if ratio >= 0.01 else "warning",
            "title": "粉丝数明显下降",
            "detail": f"{name}：较上次 {abs(diff):,}（{ratio:.1%}）",
            **base,
        }]
    return []


def _video_anomalies(video: dict, latest: dict, previous: dict, snaps: list[dict],
                     account_name: str, video_title: str) -> list[dict]:
    found: list[dict] = []
    base = {
        "account_id": int(video["account_id"]),
        "account_name": account_name,
        "aweme_id": video["aweme_id"],
        "video_title": video_title,
        "at": latest.get("collected_at"),
    }

    for metric in VIDEO_METRICS:
        column = metric["column"]
        latest_value = int(latest.get(column) or 0)
        previous_value = int(previous.get(column) or 0)
        diff = latest_value - previous_value
        drop_threshold = max(5, int(previous_value * 0.005))
        if diff < 0 and abs(diff) >= drop_threshold:
            found.append({
                "id": f"video:{video['aweme_id']}:drop:{column}",
                "type": "metric_drop",
                "severity": "warning",
                "title": f"{metric['label']}数据回退",
                "detail": f"{account_name} · {video_title}：{previous_value:,} → {latest_value:,}",
                "metric": column,
                "value": latest_value,
                "baseline": previous_value,
                **base,
            })

    # 互动突增：最近 6 个增量与中位数/MAD 比较，避免被单次异常带偏。
    for metric in VIDEO_METRICS:
        deltas = _recent_deltas(snaps, metric["column"])[-6:]
        if len(deltas) < 3:
            continue
        history = deltas[:-1]
        latest_delta = deltas[-1]
        median = statistics.median(history)
        mad = statistics.median([abs(value - median) for value in history]) if history else 0
        threshold = max(50, median * 2.5, median + 3 * 1.4826 * mad)
        if latest_delta >= threshold and latest_delta >= 50:
            found.append({
                "id": f"video:{video['aweme_id']}:spike:{metric['column']}",
                "type": "engagement_spike",
                "severity": "info",
                "title": f"{metric['label']}增速异常",
                "detail": (
                    f"{account_name} · {video_title}：本小时 +{latest_delta:,}，"
                    f"常态中位数 {median:,.0f}"
                ),
                "metric": metric["column"],
                "value": latest_delta,
                "baseline": median,
                **base,
            })
    return found


def _run_anomalies(latest_run: dict, global_stale: bool,
                   stale_accounts: int, gap_minutes: int) -> list[dict]:
    status = latest_run.get("status")
    at = latest_run.get("finished_at") or latest_run.get("started_at")
    if status == "error":
        return [{
            "id": "run:latest:error",
            "type": "run_error",
            "severity": "critical",
            "title": "最近一次采集失败",
            "detail": redact(latest_run.get("message") or "采集批次失败"),
            "at": at,
        }]
    if status == "partial":
        return [{
            "id": "run:latest:partial",
            "type": "run_partial",
            "severity": "warning",
            "title": "最近一次采集中有账号失败",
            "detail": redact(latest_run.get("message") or "部分账号失败"),
            "at": at,
        }]
    if status != "running" and global_stale:
        detail = f"最近一次采集距今超过 {int(gap_minutes)} 分钟"
        if stale_accounts:
            detail += f"，{stale_accounts} 个账号数据未更新"
        return [{
            "id": "run:latest:gap",
            "type": "run_gap",
            "severity": "warning",
            "title": "采集任务长时间未更新",
            "detail": detail,
            "affected_accounts": stale_accounts,
            "at": at,
        }]
    return []

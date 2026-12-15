"""数据新鲜度与账号采集健康摘要。"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime

from panel_metrics import timeutil
from panel_metrics.db import Database


def build(db: Database, cfg: dict, accounts: list[dict] | None = None,
          now: datetime | None = None) -> dict:
    now = (now or timeutil.now()).astimezone(timeutil.CST)
    with closing(db.connect()) as conn:
        latest_video = conn.execute("SELECT MAX(collected_at) FROM snapshots").fetchone()[0]
        latest_account = conn.execute(
            "SELECT MAX(collected_at) FROM account_snapshots"
        ).fetchone()[0]
        latest_run = conn.execute(
            "SELECT * FROM runs WHERE status IN ('ok','partial') AND finished_at IS NOT NULL "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone()
        running = conn.execute(
            "SELECT * FROM runs WHERE status='running' ORDER BY id DESC LIMIT 1"
        ).fetchone()

    latest = max(
        [dt for dt in (timeutil.parse(latest_video), timeutil.parse(latest_account)) if dt],
        default=None,
    )
    age_minutes = round((now - latest).total_seconds() / 60) if latest else None
    interval = max(1, int(cfg.get("interval_minutes", 30) or 30))
    stale_after = max(60, int(interval * 2.5))

    account_rows = []
    for account in accounts or []:
        last = timeutil.parse(account.get("last_collected_at"))
        account_age = round((now - last).total_seconds() / 60) if last else None
        status = str(account.get("last_status") or "pending")
        if account_age is None:
            health = "pending"
        elif status == "error":
            health = "error"
        elif account_age > stale_after:
            health = "stale"
        else:
            health = "ok"
        follower = account.get("followers") or {}
        latest_follower = follower.get("latest") or {}
        account_rows.append({
            "id": account.get("id"),
            "nickname": account.get("nickname") or "待采集账号",
            "enabled": int(account.get("enabled") or 0),
            "last_status": status,
            "last_collected_at": account.get("last_collected_at"),
            "age_minutes": account_age,
            "health": health,
            "follower_count": (
                int(latest_follower["follower_count"])
                if latest_follower.get("follower_count") is not None else None
            ),
            "follower_source": latest_follower.get("source") or "",
            "last_error": str(account.get("last_error") or "")[:240],
        })

    counts = {
        "total": len(account_rows),
        "ok": sum(1 for row in account_rows if row["health"] == "ok"),
        "error": sum(1 for row in account_rows if row["health"] == "error"),
        "stale": sum(1 for row in account_rows if row["health"] == "stale"),
        "pending": sum(1 for row in account_rows if row["health"] == "pending"),
    }
    if age_minutes is None:
        overall = "pending"
    elif age_minutes > stale_after:
        overall = "stale"
    elif counts["error"]:
        overall = "error"
    else:
        overall = "ok"

    return {
        "status": overall,
        "now": now.isoformat(timespec="seconds"),
        "data_updated_at": latest.isoformat(timespec="seconds") if latest else None,
        "data_age_minutes": age_minutes,
        "stale_after_minutes": stale_after,
        "interval_minutes": interval,
        "last_success_at": latest_run["finished_at"] if latest_run else None,
        "last_success_run_id": int(latest_run["id"]) if latest_run else None,
        "running_run": dict(running) if running else None,
        "accounts": account_rows,
        "counts": counts,
    }

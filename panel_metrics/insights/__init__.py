"""分析聚合入口：分时趋势 + 异常账本，供 /api/insights 使用。"""
from __future__ import annotations

from datetime import datetime

from panel_metrics import timeutil
from panel_metrics.db import Database
from panel_metrics.insights import anomalies as anomalies_mod
from panel_metrics.insights import timeline as timeline_mod


def build(db: Database, cfg: dict, hours: int = 24,
          now: datetime | None = None) -> dict:
    hours = max(1, min(168, int(hours or 24)))
    now = (now or timeutil.now()).astimezone(timeutil.CST)
    timeline = timeline_mod.build_timeline(db, now, hours)
    detected = anomalies_mod.detect(db, cfg, now, top_n=int(cfg.get("top_n", 3)))
    enabled = sum(1 for account in db.list_accounts(enabled_only=True))

    counts = {"critical": 0, "warning": 0, "info": 0}
    for item in detected:
        counts[item["severity"]] = counts.get(item["severity"], 0) + 1

    summary = dict(timeline["summary"])
    summary.update({
        "accounts": int(enabled),
        "anomaly_total": len(detected),
        **counts,
    })
    return {
        "generated_at": now.isoformat(timespec="seconds"),
        "timeline": timeline,
        "summary": summary,
        "anomalies": detected,
    }

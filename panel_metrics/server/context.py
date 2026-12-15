"""路由共享上下文。"""
from __future__ import annotations

from dataclasses import dataclass

from panel_metrics.db import Database
from panel_metrics.jobs.manager import CollectionManager
from panel_metrics.jobs.xhs_manager import XhsCollectionManager


@dataclass
class Context:
    manager: CollectionManager
    db: Database
    cfg: dict
    xhs_manager: XhsCollectionManager | None = None


def query_int(query: dict, key: str, default: int, low: int | None = None,
              high: int | None = None) -> int:
    try:
        value = int((query.get(key) or [default])[0])
    except (TypeError, ValueError):
        value = default
    if low is not None:
        value = max(low, value)
    if high is not None:
        value = min(high, value)
    return value

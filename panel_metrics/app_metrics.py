"""抖音 App 端账号指标（30 日互动粉丝、粉丝指数）。

这两个指标只出现在抖音 App 的个人主页「粉丝」页，公开网页接口和
创作者中心接口都拿不到。这里维护一份可版本化的 JSON，既保留截图
录入的历史，也避免把手工数据混进自动采集的粉丝快照。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Iterable

from panel_metrics import config

SCHEMA_VERSION = 1


def path(cfg: dict | None = None) -> Path:
    cfg = cfg or config.load_config()
    value = cfg.get("app_metrics_file") or "config/app_metrics.json"
    return config.resolve(value)


def _as_int(value) -> int | None:
    if value is None or value == "":
        return None
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def _as_time(value) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return ""
    return text


def _normalize_entry(raw: dict) -> dict | None:
    captured_at = _as_time(raw.get("captured_at") or raw.get("date"))
    interactive = _as_int(raw.get("interactive_fans_30d"))
    fans_index = _as_int(raw.get("fans_index"))
    if not captured_at or (interactive is None and fans_index is None):
        return None
    return {
        "captured_at": captured_at,
        "interactive_fans_30d": interactive,
        "fans_index": fans_index,
        "source": str(raw.get("source") or "app_screenshot").strip() or "app_screenshot",
    }


def normalize(payload: dict | None) -> dict[str, dict]:
    """把 JSON 归一化成 sec_uid -> {nickname, entries}，坏数据直接跳过。"""
    accounts = (payload or {}).get("accounts")
    if not isinstance(accounts, dict):
        return {}
    result: dict[str, dict] = {}
    for sec_uid, item in accounts.items():
        if not isinstance(item, dict):
            continue
        entries: list[dict] = []
        for raw in item.get("entries") or []:
            if isinstance(raw, dict):
                entry = _normalize_entry(raw)
                if entry:
                    entries.append(entry)
        if not entries:
            continue
        by_time = {entry["captured_at"]: entry for entry in entries}
        result[str(sec_uid)] = {
            "nickname": str(item.get("nickname") or "").strip(),
            "entries": [by_time[key] for key in sorted(by_time)],
        }
    return result


def load(cfg: dict | None = None, file_path: str | Path | None = None) -> dict[str, dict]:
    target = Path(file_path) if file_path else path(cfg)
    if not target.exists():
        return {}
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return normalize(payload)


def summarize(item: dict | None) -> dict | None:
    if not item or not item.get("entries"):
        return None
    entries = item["entries"]
    latest = entries[-1]
    previous = entries[-2] if len(entries) > 1 else None
    return {
        "nickname": item.get("nickname") or "",
        "latest": latest,
        "previous": previous,
        "delta": (
            None
            if previous is None or latest.get("interactive_fans_30d") is None
            or previous.get("interactive_fans_30d") is None
            else int(latest["interactive_fans_30d"]) - int(previous["interactive_fans_30d"])
        ),
        "count": len(entries),
        "entries": entries,
    }


def merge_accounts(accounts: Iterable[dict], metrics: dict[str, dict]) -> None:
    for account in accounts:
        item = metrics.get(str(account.get("sec_uid") or ""))
        summary = summarize(item)
        if summary:
            account["app_metrics"] = summary


def add_entry(sec_uid: str, nickname: str, entry: dict,
              cfg: dict | None = None, file_path: str | Path | None = None) -> dict:
    target = Path(file_path) if file_path else path(cfg)
    payload = {"schema": SCHEMA_VERSION, "accounts": {}}
    if target.exists():
        try:
            payload = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            payload = {"schema": SCHEMA_VERSION, "accounts": {}}
    if not isinstance(payload.get("accounts"), dict):
        payload["accounts"] = {}
    item = payload["accounts"].setdefault(sec_uid, {"nickname": nickname, "entries": []})
    if nickname:
        item["nickname"] = nickname
    normalized = _normalize_entry(entry)
    if not normalized:
        raise ValueError("指标为空或时间格式不正确")
    entries = [row for row in item.get("entries") or [] if isinstance(row, dict)]
    entries = [row for row in entries if _as_time(row.get("captured_at") or row.get("date")) != normalized["captured_at"]]
    entries.append(normalized)
    item["entries"] = sorted(entries, key=lambda row: _as_time(row.get("captured_at") or row.get("date")))
    payload["schema"] = SCHEMA_VERSION
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return normalized

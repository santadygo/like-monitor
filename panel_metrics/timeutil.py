"""统一时间口径：全项目一律使用东八区（CST）。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

CST = timezone(timedelta(hours=8))


def now() -> datetime:
    return datetime.now(CST)


def now_iso() -> str:
    return now().isoformat(timespec="seconds")


def parse(value: str | None) -> datetime | None:
    """解析 ISO 时间戳；无时区信息时按东八区解释。"""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return dt.astimezone(CST) if dt.tzinfo else dt.replace(tzinfo=CST)


def ts_to_iso(stamp: int | None) -> str | None:
    """秒级 Unix 时间戳 → ISO 字符串。"""
    if not stamp:
        return None
    return datetime.fromtimestamp(int(stamp), CST).isoformat(timespec="seconds")


def epoch(value: int | None) -> datetime | None:
    """秒/毫秒 Unix 时间戳 → datetime。"""
    try:
        stamp = int(value)
    except (TypeError, ValueError):
        return None
    if stamp > 10_000_000_000:
        stamp //= 1000
    try:
        return datetime.fromtimestamp(stamp, CST)
    except (OSError, OverflowError, ValueError):
        return None

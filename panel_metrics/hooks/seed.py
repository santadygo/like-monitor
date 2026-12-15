"""把本地账号清单同步到 GitHub 的 seed/accounts.json。

GitHub Actions 每次运行会先恢复 state 分支数据库，再把 seed/accounts.json
upsert 进去。本地新增账号后只写本地 SQLite 不会被云端采集，需要推送 seed。
本地删除的账号写 deleted=true 墓碑，由下一次 Actions 清理云端库。
"""
from __future__ import annotations

import json
import subprocess
import threading
from pathlib import Path
from typing import Any

from panel_metrics import config
from panel_metrics.db import Database
from panel_metrics.hooks import state_sync

_SEED_LOCK = threading.Lock()


class SeedSyncError(Exception):
    """可安全展示给界面的账号同步错误。"""


def _git(repo: Path, args: list[str], timeout: int = 60) -> subprocess.CompletedProcess:
    try:
        return state_sync.git(repo, args, timeout=timeout)
    except state_sync.RemoteSyncError as exc:
        raise SeedSyncError(str(exc)) from None


def _load_seed(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SeedSyncError(f"读取 GitHub 账号清单失败：{exc}") from None
    if not isinstance(data, list):
        raise SeedSyncError("GitHub 账号清单必须是 JSON 数组")
    rows = []
    for row in data:
        if not isinstance(row, dict):
            continue
        sec_uid = str(row.get("sec_uid") or "").strip()
        if not sec_uid:
            continue
        item = dict(row)
        item["sec_uid"] = sec_uid
        item["nickname"] = str(item.get("nickname") or "")
        item["profile_url"] = str(
            item.get("profile_url") or f"https://www.douyin.com/user/{sec_uid}"
        )
        rows.append(item)
    return rows


def export_seed(db: Database, seed_path: str | Path) -> dict[str, Any]:
    """把本地账号合并进 seed；返回变更统计。"""
    seed_file = Path(seed_path)
    local_accounts = db.list_accounts()
    if not local_accounts:
        raise SeedSyncError("本地数据库还没有账号")

    seeds = _load_seed(seed_file)
    by_uid = {row["sec_uid"]: row for row in seeds}
    local_uids = {str(account.get("sec_uid") or "").strip() for account in local_accounts}
    added = updated = 0

    for account in local_accounts:
        sec_uid = str(account.get("sec_uid") or "").strip()
        if not sec_uid:
            continue
        nickname = str(account.get("nickname") or "")
        profile_url = str(
            account.get("profile_url") or f"https://www.douyin.com/user/{sec_uid}"
        )
        row = by_uid.get(sec_uid)
        if row is None:
            by_uid[sec_uid] = {
                "sec_uid": sec_uid,
                "nickname": nickname,
                "profile_url": profile_url,
                "enabled": bool(account.get("enabled", 1)),
                "deleted": False,
            }
            added += 1
            continue
        changed = False
        for key, value in (
            ("nickname", nickname),
            ("profile_url", profile_url),
            ("enabled", bool(account.get("enabled", 1))),
        ):
            if row.get(key) != value:
                row[key] = value
                changed = True
        if row.get("deleted") is not False:
            row["deleted"] = False
            changed = True
        if changed:
            updated += 1

    # seed 里有、本地没有 = 用户在本地删除了账号。写墓碑而不是直接丢掉。
    removed = 0
    for sec_uid, row in by_uid.items():
        if sec_uid in local_uids or row.get("deleted") is True:
            continue
        row["deleted"] = True
        removed += 1
        updated += 1

    ordered = []
    seen = set()
    for row in seeds:
        uid = row["sec_uid"]
        if uid in seen:
            continue
        seen.add(uid)
        ordered.append(by_uid[uid])
    for uid, row in by_uid.items():
        if uid not in seen:
            ordered.append(row)

    changed = bool(added or updated) or not seed_file.exists()
    if changed:
        seed_file.parent.mkdir(parents=True, exist_ok=True)
        with seed_file.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(ordered, ensure_ascii=False, indent=2) + "\n")
    return {
        "changed": changed,
        "added": added,
        "updated": updated,
        "removed": removed,
        "total": len(ordered),
        "seed_path": str(seed_file),
    }


def sync_seed(db: Database, repo_path: str | Path | None = None,
              seed_path: str | Path | None = None) -> dict[str, Any]:
    """串行执行，避免重复点击产生重复提交。"""
    with _SEED_LOCK:
        return _sync_seed(db, repo_path, seed_path)


def _sync_seed(db: Database, repo_path: str | Path | None = None,
               seed_path: str | Path | None = None) -> dict[str, Any]:
    """生成 seed、提交并推送；下一次 Actions 运行会纳入新账号。"""
    repo = Path(repo_path or config.APP_DIR)
    seed_file = Path(seed_path or repo / "seed" / "accounts.json")
    exported = export_seed(db, seed_file)
    if not exported["changed"]:
        return {
            "message": "GitHub 账号清单已是最新，无需提交",
            **exported,
        }

    _git(repo, ["add", "--", "seed/accounts.json"])
    try:
        _git(repo, [
            "commit",
            "-m",
            f"chore: 同步本地账号到 GitHub（新增 {exported['added']}，更新 {exported['updated']}，删除 {exported.get('removed', 0)}）",
            "--",
            "seed/accounts.json",
        ])
    except SeedSyncError:
        raise SeedSyncError("账号清单已写入，但 Git 提交失败") from None
    sha = _git(repo, ["rev-parse", "--short", "HEAD"]).stdout.decode("ascii", "ignore").strip()
    try:
        _git(repo, ["push", "origin", "main"], timeout=120)
    except SeedSyncError:
        raise SeedSyncError(f"账号清单已提交（{sha}），但推送到 GitHub 失败，请检查网络后重试") from None

    return {
        "message": (
            f"已同步账号清单（新增 {exported['added']}、更新 {exported['updated']}、"
            f"删除 {exported.get('removed', 0)}）"
        ),
        "commit": sha,
        **exported,
    }

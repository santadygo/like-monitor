"""从 GitHub Actions 的 state 分支同步数据库到本地。

安全边界：
- 只读取 state 分支的 data/panel_metrics.db，不接触其他仓库内容；
- 远端不比本地新时不覆盖；
- 覆盖前自动备份本地库；
- 同步后保留本地账号的分组、标签和启停状态。
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import tempfile
import threading
from contextlib import closing
from datetime import datetime
from pathlib import Path

from panel_metrics import config

STATE_BRANCH = "state"
STATE_DB_PATH = "data/panel_metrics.db"
REQUIRED_TABLES = (
    "accounts", "account_snapshots", "videos", "snapshots", "runs", "alert_log",
)


class RemoteSyncError(Exception):
    """可安全展示给界面的同步错误。"""


def find_git() -> str | None:
    found = shutil.which("git")
    if found:
        return found
    candidates = []
    for env_name in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        base = os.environ.get(env_name)
        if base:
            candidates.extend([
                Path(base) / "Git" / "cmd" / "git.exe",
                Path(base) / "Git" / "bin" / "git.exe",
            ])
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates.append(Path(local) / "Programs" / "Git" / "cmd" / "git.exe")
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def git(repo: Path, args: list[str], timeout: int = 30) -> subprocess.CompletedProcess:
    executable = find_git()
    if not executable:
        raise RemoteSyncError("本机未找到 git，无法读取 state 分支")
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"

    def run(command: list[str]) -> subprocess.CompletedProcess:
        try:
            return subprocess.run(
                command,
                cwd=str(repo),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise RemoteSyncError("读取 state 分支超时") from None

    proc = run([executable, *args])
    if proc.returncode != 0:
        # 本机代理偶发 TLS 断连时，直连 GitHub 往往可用；只对连接类错误
        # 做一次无代理重试，认证/分支不存在等错误不重试。
        detail = (proc.stderr or b"").decode("utf-8", "ignore").lower()
        if any(marker in detail for marker in ("tls connect error", "ssl routines", "unable to access")):
            proc = run([executable, "-c", "http.proxy=", "-c", "https.proxy=", *args])
    if proc.returncode != 0:
        # 不把 git stderr 原样返回，避免终端输出里混入带凭据的远端地址。
        raise RemoteSyncError("无法读取 GitHub state 分支，请检查网络和 Git 凭据")
    return proc


def _fetch_state_db(repo: Path) -> Path:
    git(repo, ["fetch", "origin", STATE_BRANCH, "--depth=1"])
    proc = git(repo, ["show", f"FETCH_HEAD:{STATE_DB_PATH}"], timeout=60)
    sync_dir = config.DATA_DIR / "sync"
    sync_dir.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix="state-", suffix=".db", dir=sync_dir)
    os.close(fd)
    path = Path(name)
    path.write_bytes(proc.stdout)
    if len(proc.stdout) < 4096:
        path.unlink(missing_ok=True)
        raise RemoteSyncError("state 分支没有有效的数据库文件")
    return path


def _summary(path: Path) -> dict:
    if not path.exists() or path.stat().st_size < 4096:
        raise RemoteSyncError("数据库文件不存在或为空")
    try:
        header = path.read_bytes()[:16]
    except OSError:
        raise RemoteSyncError("无法读取数据库文件") from None
    if header != b"SQLite format 3\x00":
        raise RemoteSyncError("远端文件不是 SQLite 数据库")
    try:
        with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=15)) as conn:
            tables = {
                row[0] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            missing = [name for name in REQUIRED_TABLES if name not in tables]
            if missing:
                raise RemoteSyncError("远端数据库结构不完整：" + "、".join(missing))
            counts = {
                table: int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
                for table in REQUIRED_TABLES
            }
            latest_values = []
            for sql in (
                "SELECT MAX(collected_at) FROM account_snapshots",
                "SELECT MAX(collected_at) FROM snapshots",
                "SELECT MAX(finished_at) FROM runs",
            ):
                value = conn.execute(sql).fetchone()[0]
                if value:
                    latest_values.append(str(value))
            latest = max(latest_values) if latest_values else ""
    except sqlite3.DatabaseError:
        raise RemoteSyncError("读取远端数据库失败") from None
    return {"counts": counts, "latest": latest}


def _local_account_meta(path: Path) -> dict[str, tuple[int, str, str]]:
    with closing(sqlite3.connect(str(path), timeout=15)) as conn:
        rows = conn.execute("SELECT sec_uid, enabled, group_name, tags FROM accounts").fetchall()
    return {
        str(row[0]): (int(row[1] or 0), str(row[2] or ""), str(row[3] or ""))
        for row in rows
    }


def _account_uids(path: Path) -> set[str]:
    with closing(sqlite3.connect(str(path), timeout=15)) as conn:
        return {str(row[0]) for row in conn.execute("SELECT sec_uid FROM accounts").fetchall()}


XHS_TABLES = (
    "xhs_accounts",
    "xhs_account_snapshots",
    "xhs_notes",
    "xhs_note_snapshots",
    "xhs_queries",
    "xhs_note_hits",
)


def _snapshot_xhs_tables(path: Path) -> dict[str, tuple[list[str], list[tuple]]]:
    """在覆盖前保存本地小红书数据；远端 state 旧库没有这些表。"""
    if not path.exists():
        return {}
    snapshot: dict[str, tuple[list[str], list[tuple]]] = {}
    try:
        with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30)) as conn:
            tables = {
                str(row[0]) for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            for table in XHS_TABLES:
                if table not in tables:
                    continue
                columns = [str(row[1]) for row in conn.execute(f'PRAGMA table_info("{table}")')]
                if not columns:
                    continue
                quoted = ", ".join(f'"{name}"' for name in columns)
                rows = [tuple(row) for row in conn.execute(f'SELECT {quoted} FROM "{table}"')]
                snapshot[table] = (columns, rows)
    except sqlite3.DatabaseError:
        return {}
    return snapshot


def _restore_xhs_tables(path: Path, snapshot: dict[str, tuple[list[str], list[tuple]]]) -> None:
    if not snapshot:
        return
    # 远端旧库可能没有小红书表；先补齐当前 schema。
    from panel_metrics.db import Database

    Database(path).init()
    with closing(sqlite3.connect(str(path), timeout=30)) as conn:
        conn.execute("PRAGMA foreign_keys=OFF")
        for table, (columns, rows) in snapshot.items():
            if not rows:
                continue
            quoted = ", ".join(f'"{name}"' for name in columns)
            placeholders = ", ".join("?" for _ in columns)
            conn.executemany(
                f'INSERT OR REPLACE INTO "{table}" ({quoted}) VALUES ({placeholders})',
                rows,
            )
        conn.commit()
        conn.execute("PRAGMA foreign_keys=ON")


def _prune_backups(backup_dir: Path, keep: int = 24) -> None:
    files = sorted(
        backup_dir.glob("panel_metrics-before-sync-*.db"),
        key=lambda item: item.stat().st_mtime,
        reverse=True,
    )
    for old in files[keep:]:
        try:
            old.unlink()
        except OSError:
            pass


def _apply_remote(local_path: Path, remote_path: Path) -> dict:
    """用远端库覆盖本地库，并恢复本地账号的分组/标签/启停与小红书数据。"""
    meta = _local_account_meta(local_path)
    xhs_snapshot = _snapshot_xhs_tables(local_path)
    backup_dir = config.DATA_DIR / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_path = backup_dir / f"panel_metrics-before-sync-{stamp}.db"

    with closing(sqlite3.connect(str(local_path), timeout=30)) as local_conn:
        with closing(sqlite3.connect(str(backup_path), timeout=30)) as backup_conn:
            local_conn.backup(backup_conn)
        with closing(sqlite3.connect(f"file:{remote_path}?mode=ro", uri=True, timeout=30)) as remote_conn:
            remote_conn.backup(local_conn)
        for sec_uid, (enabled, group_name, tags) in meta.items():
            local_conn.execute(
                "UPDATE accounts SET enabled=?, group_name=?, tags=? WHERE sec_uid=?",
                (enabled, group_name, tags, sec_uid),
            )
        local_conn.commit()

    _restore_xhs_tables(local_path, xhs_snapshot)
    _prune_backups(backup_dir)
    return {"backup": backup_path.name, "xhs_restored": sum(len(rows) for _, rows in xhs_snapshot.values())}


def sync_from_state(
    db_path: str | Path,
    repo_path: str | Path | None = None,
    force: bool = False,
) -> dict:
    """拉取 state 分支；默认只有远端更新时才覆盖本地。

    force=True 用于本机切到云端单写后收敛分叉：云端是唯一写入方，即使本地
    文件时间更新也以云端为准；抖音账号仍拒绝覆盖“远端没有的本地账号”，
    小红书账号及其笔记/快照在覆盖后单独恢复，避免被旧 state 库清空。
    """
    db_path = Path(db_path)
    repo = Path(repo_path or config.APP_DIR)
    remote_path = _fetch_state_db(repo)
    try:
        remote = _summary(remote_path)
        local = _summary(db_path)
        if not remote["latest"]:
            raise RemoteSyncError("state 分支没有可同步的采集数据")
        if remote["counts"].get("accounts", 0) <= 0:
            raise RemoteSyncError("state 分支数据库没有账号")
        local_only = sorted(_account_uids(db_path) - _account_uids(remote_path))
        if local_only:
            raise RemoteSyncError(
                f"本地有 {len(local_only)} 个账号尚未同步到 GitHub，"
                "直接拉取远端会丢掉这些账号；请先点「同步账号到 GitHub」，"
                "等下一次 Actions 采集后再同步远端。"
            )
        if local["latest"] and remote["latest"] <= local["latest"] and not force:
            return {
                "synced": False,
                "message": "远端没有比本地更新的数据，未覆盖本地库",
                "local_latest": local["latest"],
                "remote_latest": remote["latest"],
                "local_counts": local["counts"],
                "remote_counts": remote["counts"],
            }
        applied = _apply_remote(db_path, remote_path)
        return {
            "synced": True,
            "message": "已同步远端数据库" + ("（强制以云端为准）" if force else ""),
            "local_latest": remote["latest"],
            "remote_latest": remote["latest"],
            "local_counts": remote["counts"],
            "remote_counts": remote["counts"],
            "backup": applied["backup"],
        }
    finally:
        remote_path.unlink(missing_ok=True)


def start_periodic_sync(db_path: str | Path, cfg: dict, stop_event: threading.Event) -> threading.Thread:
    """云端单写模式下定时拉取 state，避免本机页面停在启动时的旧数据。"""
    interval = max(60, int(cfg.get("interval_minutes", 30)) * 60)
    retry = min(300, interval)

    def worker() -> None:
        delay = interval
        while not stop_event.wait(delay):
            try:
                result = sync_from_state(Path(db_path), force=False)
                if result.get("synced"):
                    print(f"[state-sync] 已同步云端数据：{result.get('remote_latest')}", flush=True)
                delay = interval
            except Exception as exc:
                print(f"[state-sync] 定时同步跳过：{type(exc).__name__}: {exc}", flush=True)
                delay = retry

    thread = threading.Thread(target=worker, name="state-sync", daemon=True)
    thread.start()
    return thread

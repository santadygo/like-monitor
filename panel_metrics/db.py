"""SQLite 数据层。

设计原则
--------
- 账号与作品是「实体」，每次采集写一条快照（append-only），不覆盖历史。
- 面板只展示每个账号按发布时间倒序的前 N 条作品，库里保留所有见过的作品。
- 播放量不可见时 play_visible=0，明确表示「不可见」而不是真实 0。
- 粉丝精确值（douyin_web）与千位兜底（iesdouyin_user_info）分源隔离，
  只要账号有过精确快照，兜底值不再写入，避免污染趋势。

数据库文件与 GitHub state 分支互通，表结构变更必须保持向后兼容。
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from panel_metrics import timeutil

MAX_SNAPSHOTS_PER_VIDEO = 300
FOLLOWER_EXACT_SOURCE = "douyin_web"

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS accounts (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    sec_uid           TEXT NOT NULL UNIQUE,
    nickname          TEXT,
    avatar_url        TEXT,
    profile_url       TEXT NOT NULL,
    enabled           INTEGER NOT NULL DEFAULT 1,
    group_name        TEXT NOT NULL DEFAULT '',
    tags              TEXT NOT NULL DEFAULT '',
    created_at        TEXT NOT NULL,
    last_collected_at TEXT,
    last_status       TEXT,
    last_error        TEXT
);

CREATE TABLE IF NOT EXISTS account_snapshots (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id     INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    run_id         INTEGER REFERENCES runs(id) ON DELETE SET NULL,
    collected_at   TEXT NOT NULL,
    follower_count INTEGER,
    following_count INTEGER,
    source         TEXT NOT NULL DEFAULT 'douyin_web',
    UNIQUE(run_id, account_id)
);
CREATE INDEX IF NOT EXISTS idx_account_snapshots_account_time
    ON account_snapshots(account_id, collected_at DESC);
CREATE INDEX IF NOT EXISTS idx_account_snapshots_time
    ON account_snapshots(collected_at DESC);

CREATE TABLE IF NOT EXISTS videos (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id    INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    aweme_id      TEXT NOT NULL UNIQUE,
    title         TEXT,
    cover_url     TEXT,
    share_url     TEXT,
    create_time   INTEGER NOT NULL,
    duration_ms   INTEGER,
    is_top        INTEGER NOT NULL DEFAULT 0,
    first_seen_at TEXT NOT NULL,
    last_seen_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_videos_account_time
    ON videos(account_id, create_time DESC);

CREATE TABLE IF NOT EXISTS snapshots (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id      INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    run_id        INTEGER REFERENCES runs(id) ON DELETE SET NULL,
    collected_at  TEXT NOT NULL,
    play_count    INTEGER,
    digg_count    INTEGER,
    comment_count INTEGER,
    share_count   INTEGER,
    collect_count INTEGER,
    play_visible  INTEGER NOT NULL DEFAULT 0,
    source        TEXT NOT NULL DEFAULT 'douyin_web',
    UNIQUE(run_id, video_id)
);
CREATE INDEX IF NOT EXISTS idx_snapshots_video_time
    ON snapshots(video_id, collected_at DESC);
CREATE INDEX IF NOT EXISTS idx_snapshots_time
    ON snapshots(collected_at DESC);

CREATE TABLE IF NOT EXISTS runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at    TEXT NOT NULL,
    finished_at   TEXT,
    trigger       TEXT NOT NULL,
    status        TEXT NOT NULL,
    platform      TEXT NOT NULL DEFAULT 'douyin',
    account_total INTEGER NOT NULL DEFAULT 0,
    account_ok    INTEGER NOT NULL DEFAULT 0,
    account_failed INTEGER NOT NULL DEFAULT 0,
    message       TEXT
);

CREATE TABLE IF NOT EXISTS alert_log (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    alert_key TEXT NOT NULL,
    sent_at   TEXT NOT NULL,
    channel   TEXT NOT NULL DEFAULT '',
    severity  TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_alert_log_key_time
    ON alert_log(alert_key, sent_at DESC);

-- 小红书：账号、笔记实体、互动快照。
-- xhs_queries/xhs_note_hits 是早期关键词版本的兼容表，账号采集不再写入。
CREATE TABLE IF NOT EXISTS xhs_accounts (
    id                     INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id                TEXT NOT NULL UNIQUE,
    red_id                 TEXT,
    nickname               TEXT,
    avatar_url             TEXT,
    profile_url            TEXT NOT NULL,
    description            TEXT,
    ip_location            TEXT,
    enabled                INTEGER NOT NULL DEFAULT 1,
    follower_count         INTEGER NOT NULL DEFAULT 0,
    following_count        INTEGER NOT NULL DEFAULT 0,
    liked_count            INTEGER NOT NULL DEFAULT 0,
    collected_count        INTEGER NOT NULL DEFAULT 0,
    liked_collected_count  INTEGER NOT NULL DEFAULT 0,
    posted_count           INTEGER NOT NULL DEFAULT 0,
    created_at             TEXT NOT NULL,
    last_collected_at      TEXT,
    last_status            TEXT,
    last_error             TEXT
);

CREATE TABLE IF NOT EXISTS xhs_queries (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    query             TEXT NOT NULL,
    query_type        TEXT NOT NULL DEFAULT 'keyword',
    enabled           INTEGER NOT NULL DEFAULT 1,
    max_notes         INTEGER NOT NULL DEFAULT 20,
    created_at        TEXT NOT NULL,
    last_collected_at TEXT,
    last_status       TEXT,
    last_error        TEXT,
    UNIQUE(query, query_type)
);

CREATE TABLE IF NOT EXISTS xhs_notes (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    note_id       TEXT NOT NULL UNIQUE,
    account_id    INTEGER REFERENCES xhs_accounts(id) ON DELETE CASCADE,
    title         TEXT,
    content       TEXT,
    author_id     TEXT,
    author_name   TEXT,
    author_avatar TEXT,
    create_time   INTEGER NOT NULL DEFAULT 0,
    note_type     TEXT NOT NULL DEFAULT 'normal',
    cover_url     TEXT,
    share_url     TEXT,
    image_urls    TEXT NOT NULL DEFAULT '[]',
    video_url     TEXT,
    tags          TEXT NOT NULL DEFAULT '[]',
    first_seen_at TEXT NOT NULL,
    last_seen_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_xhs_notes_time
    ON xhs_notes(create_time DESC, id DESC);

CREATE TABLE IF NOT EXISTS xhs_account_snapshots (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id            INTEGER NOT NULL REFERENCES xhs_accounts(id) ON DELETE CASCADE,
    run_id                INTEGER REFERENCES runs(id) ON DELETE SET NULL,
    collected_at          TEXT NOT NULL,
    follower_count        INTEGER NOT NULL DEFAULT 0,
    following_count       INTEGER NOT NULL DEFAULT 0,
    liked_count           INTEGER NOT NULL DEFAULT 0,
    collected_count       INTEGER NOT NULL DEFAULT 0,
    liked_collected_count INTEGER NOT NULL DEFAULT 0,
    posted_count          INTEGER NOT NULL DEFAULT 0,
    source                TEXT NOT NULL DEFAULT 'xhs_web',
    UNIQUE(run_id, account_id)
);
CREATE INDEX IF NOT EXISTS idx_xhs_account_snapshots_account_time
    ON xhs_account_snapshots(account_id, collected_at DESC);
CREATE INDEX IF NOT EXISTS idx_xhs_account_snapshots_time
    ON xhs_account_snapshots(collected_at DESC);

CREATE TABLE IF NOT EXISTS xhs_note_hits (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    query_id      INTEGER NOT NULL REFERENCES xhs_queries(id) ON DELETE CASCADE,
    note_id       TEXT NOT NULL REFERENCES xhs_notes(note_id) ON DELETE CASCADE,
    first_seen_at TEXT NOT NULL,
    last_seen_at  TEXT NOT NULL,
    UNIQUE(query_id, note_id)
);
CREATE INDEX IF NOT EXISTS idx_xhs_note_hits_note
    ON xhs_note_hits(note_id, last_seen_at DESC);
CREATE INDEX IF NOT EXISTS idx_xhs_note_hits_query
    ON xhs_note_hits(query_id, last_seen_at DESC);

CREATE TABLE IF NOT EXISTS xhs_note_snapshots (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    note_id         TEXT NOT NULL REFERENCES xhs_notes(note_id) ON DELETE CASCADE,
    run_id          INTEGER REFERENCES runs(id) ON DELETE SET NULL,
    collected_at    TEXT NOT NULL,
    liked_count     INTEGER NOT NULL DEFAULT 0,
    collected_count INTEGER NOT NULL DEFAULT 0,
    comment_count   INTEGER NOT NULL DEFAULT 0,
    share_count     INTEGER NOT NULL DEFAULT 0,
    source          TEXT NOT NULL DEFAULT 'xhs_web',
    UNIQUE(run_id, note_id)
);
CREATE INDEX IF NOT EXISTS idx_xhs_note_snapshots_note_time
    ON xhs_note_snapshots(note_id, collected_at DESC);
CREATE INDEX IF NOT EXISTS idx_xhs_note_snapshots_time
    ON xhs_note_snapshots(collected_at DESC);
"""

_ACCOUNT_FIELDS = (
    "id", "sec_uid", "nickname", "avatar_url", "profile_url", "enabled",
    "group_name", "tags", "created_at", "last_collected_at", "last_status", "last_error",
)
_SNAPSHOT_FIELDS = (
    "id", "video_id", "run_id", "collected_at", "play_count", "digg_count",
    "comment_count", "share_count", "collect_count", "play_visible", "source",
)
_ACCOUNT_SNAPSHOT_FIELDS = (
    "id", "account_id", "run_id", "collected_at", "follower_count",
    "following_count", "source",
)
_XHS_SNAPSHOT_FIELDS = (
    "id", "note_id", "run_id", "collected_at", "liked_count",
    "collected_count", "comment_count", "share_count", "source",
)
_XHS_ACCOUNT_FIELDS = (
    "id", "user_id", "red_id", "nickname", "avatar_url", "profile_url",
    "description", "ip_location", "enabled", "follower_count", "following_count",
    "liked_count", "collected_count", "liked_collected_count", "posted_count",
    "created_at", "last_collected_at", "last_status", "last_error",
)
_XHS_ACCOUNT_SNAPSHOT_FIELDS = (
    "id", "account_id", "run_id", "collected_at", "follower_count",
    "following_count", "liked_count", "collected_count",
    "liked_collected_count", "posted_count", "source",
)


class Database:
    """把所有 SQL 收拢到一个入口，避免各模块散落裸查询。"""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    # ---------------- 连接与初始化 ----------------

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def init(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as conn:
            conn.executescript(SCHEMA)
            self._migrate(conn)
            conn.commit()

    @staticmethod
    def _migrate(conn: sqlite3.Connection) -> None:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(accounts)").fetchall()}
        for name, definition in {
            "group_name": "TEXT NOT NULL DEFAULT ''",
            "tags": "TEXT NOT NULL DEFAULT ''",
        }.items():
            if name not in columns:
                conn.execute(f"ALTER TABLE accounts ADD COLUMN {name} {definition}")
        run_columns = {row[1] for row in conn.execute("PRAGMA table_info(runs)").fetchall()}
        if "platform" not in run_columns:
            # 旧库没有平台字段；历史批次全部按抖音处理。
            conn.execute("ALTER TABLE runs ADD COLUMN platform TEXT NOT NULL DEFAULT 'douyin'")
        xhs_note_columns = {
            row[1] for row in conn.execute("PRAGMA table_info(xhs_notes)").fetchall()
        }
        if "account_id" not in xhs_note_columns:
            # 早期关键词版本没有账号归属；补列后旧笔记 account_id 为空。
            conn.execute("ALTER TABLE xhs_notes ADD COLUMN account_id INTEGER")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_xhs_notes_account_time "
            "ON xhs_notes(account_id, create_time DESC, id DESC)"
        )

    # ---------------- 采集批次 ----------------

    def create_run(self, trigger: str, account_total: int,
                   platform: str = "douyin") -> int:
        with closing(self.connect()) as conn:
            cur = conn.execute(
                "INSERT INTO runs (started_at, trigger, status, platform, account_total) "
                "VALUES (?,?,?,?,?)",
                (timeutil.now_iso(), trigger, "running", platform, account_total),
            )
            conn.commit()
            return int(cur.lastrowid)

    def finish_run(self, run_id: int, status: str, ok: int, failed: int,
                   message: str = "") -> None:
        with closing(self.connect()) as conn:
            conn.execute(
                "UPDATE runs SET finished_at=?, status=?, account_ok=?, account_failed=?, message=? "
                "WHERE id=?",
                (timeutil.now_iso(), status, ok, failed, message[:2000], run_id),
            )
            conn.commit()

    def update_run_progress(self, run_id: int, message: str) -> None:
        with closing(self.connect()) as conn:
            conn.execute("UPDATE runs SET message=? WHERE id=?", (message[:2000], run_id))
            conn.commit()

    def recover_interrupted_runs(self) -> int:
        """把进程崩溃遗留的 running 批次标记为失败，避免永久转圈。"""
        with closing(self.connect()) as conn:
            cur = conn.execute(
                "UPDATE runs SET status='error', finished_at=?, "
                "account_failed=account_total, "
                "message=CASE WHEN message IS NULL OR message='' THEN '进程中断，采集未完成' "
                "ELSE message || ' · 进程中断' END "
                "WHERE status='running'",
                (timeutil.now_iso(),),
            )
            conn.commit()
            return int(cur.rowcount or 0)

    def list_runs(self, limit: int = 10, platform: str | None = None) -> list[dict]:
        sql = "SELECT * FROM runs"
        params: list = []
        if platform:
            sql += " WHERE platform=?"
            params.append(platform)
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        with closing(self.connect()) as conn:
            return [dict(row) for row in conn.execute(sql, tuple(params)).fetchall()]

    def find_run(self, run_id: int) -> dict | None:
        with closing(self.connect()) as conn:
            row = conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
            return dict(row) if row else None

    # ---------------- 账号 ----------------

    def upsert_account(self, sec_uid: str, profile_url: str, nickname: str | None = None,
                       avatar_url: str | None = None, group_name: str | None = None,
                       tags: str | None = None) -> dict:
        with closing(self.connect()) as conn:
            row = conn.execute("SELECT * FROM accounts WHERE sec_uid=?", (sec_uid,)).fetchone()
            if row:
                conn.execute(
                    "UPDATE accounts SET profile_url=?, nickname=COALESCE(?, nickname), "
                    "avatar_url=COALESCE(?, avatar_url), group_name=COALESCE(?, group_name), "
                    "tags=COALESCE(?, tags) WHERE sec_uid=?",
                    (profile_url, nickname or None, avatar_url or None,
                     group_name, tags, sec_uid),
                )
                conn.commit()
                return dict(conn.execute(
                    "SELECT * FROM accounts WHERE sec_uid=?", (sec_uid,)
                ).fetchone())
            cur = conn.execute(
                "INSERT INTO accounts (sec_uid, nickname, avatar_url, profile_url, "
                "group_name, tags, created_at) VALUES (?,?,?,?,?,?,?)",
                (sec_uid, nickname, avatar_url, profile_url,
                 (group_name or "").strip(), (tags or "").strip(), timeutil.now_iso()),
            )
            conn.commit()
            return dict(conn.execute(
                "SELECT * FROM accounts WHERE id=?", (cur.lastrowid,)
            ).fetchone())

    def get_account(self, account_id: int) -> dict | None:
        with closing(self.connect()) as conn:
            row = conn.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone()
            return dict(row) if row else None

    def list_accounts(self, enabled_only: bool = False) -> list[dict]:
        sql = "SELECT * FROM accounts"
        if enabled_only:
            sql += " WHERE enabled=1"
        sql += " ORDER BY id ASC"
        with closing(self.connect()) as conn:
            return [dict(row) for row in conn.execute(sql).fetchall()]

    def delete_account(self, account_id: int) -> bool:
        with closing(self.connect()) as conn:
            cur = conn.execute("DELETE FROM accounts WHERE id=?", (account_id,))
            conn.commit()
            return cur.rowcount > 0

    def set_account_enabled(self, account_id: int, enabled: bool) -> bool:
        with closing(self.connect()) as conn:
            cur = conn.execute(
                "UPDATE accounts SET enabled=? WHERE id=?", (1 if enabled else 0, account_id)
            )
            conn.commit()
            return cur.rowcount > 0

    def update_account_meta(self, account_id: int, group_name: str | None = None,
                            tags: str | None = None) -> bool:
        with closing(self.connect()) as conn:
            cur = conn.execute(
                "UPDATE accounts SET group_name=COALESCE(?, group_name), "
                "tags=COALESCE(?, tags) WHERE id=?",
                (group_name, tags, account_id),
            )
            conn.commit()
            return cur.rowcount > 0

    def update_account_result(self, account_id: int, status: str, error: str = "",
                              nickname: str | None = None,
                              avatar_url: str | None = None) -> None:
        with closing(self.connect()) as conn:
            conn.execute(
                "UPDATE accounts SET last_collected_at=?, last_status=?, last_error=?, "
                "nickname=COALESCE(?, nickname), avatar_url=COALESCE(?, avatar_url) WHERE id=?",
                (timeutil.now_iso(), status, error[:1000],
                 nickname or None, avatar_url or None, account_id),
            )
            conn.commit()

    def groups(self) -> list[str]:
        with closing(self.connect()) as conn:
            rows = conn.execute(
                "SELECT DISTINCT group_name FROM accounts "
                "WHERE group_name IS NOT NULL AND group_name!='' ORDER BY group_name"
            ).fetchall()
            return [str(row[0]) for row in rows]

    # ---------------- 账号快照（粉丝） ----------------

    def insert_account_snapshot(self, account_id: int, run_id: int, stats: dict) -> int | None:
        """记录账号级粉丝快照；粉丝数未知或口径冲突时不写入。"""
        follower_count = stats.get("follower_count")
        if follower_count is None:
            return None
        source = stats.get("source") or FOLLOWER_EXACT_SOURCE
        with closing(self.connect()) as conn:
            if source != FOLLOWER_EXACT_SOURCE:
                # 只要账号有过精确快照，就不再写入千位取整兜底值。
                exact = conn.execute(
                    "SELECT 1 FROM account_snapshots WHERE account_id=? AND source=? "
                    "AND follower_count IS NOT NULL "
                    "ORDER BY collected_at DESC, id DESC LIMIT 1",
                    (account_id, FOLLOWER_EXACT_SOURCE),
                ).fetchone()
                if exact:
                    return None
            cur = conn.execute(
                "INSERT OR IGNORE INTO account_snapshots "
                "(account_id, run_id, collected_at, follower_count, following_count, source) "
                "VALUES (?,?,?,?,?,?)",
                (
                    account_id,
                    run_id,
                    timeutil.now_iso(),
                    int(follower_count),
                    int(stats["following_count"]) if stats.get("following_count") is not None else None,
                    source,
                ),
            )
            conn.commit()
            return int(cur.lastrowid) if cur.rowcount else None

    def account_follower_summary(self, account_id: int) -> dict:
        with closing(self.connect()) as conn:
            snaps = [dict(row) for row in conn.execute(
                "SELECT * FROM account_snapshots WHERE account_id=? "
                "ORDER BY collected_at DESC, id DESC LIMIT 2",
                (account_id,),
            ).fetchall()]
            count = conn.execute(
                "SELECT COUNT(*) FROM account_snapshots WHERE account_id=?", (account_id,)
            ).fetchone()[0]
        return {
            "latest": snaps[0] if snaps else None,
            "previous": snaps[1] if len(snaps) > 1 else None,
            "snapshot_count": count,
        }

    def account_snapshots(self, account_id: int, limit: int | None = 300,
                          since: str | None = None) -> list[dict]:
        """按时间正序返回账号快照；limit 取最新 N 条，since 带窗口前基线。"""
        with closing(self.connect()) as conn:
            if since:
                baseline = conn.execute(
                    "SELECT * FROM account_snapshots WHERE account_id=? AND collected_at<? "
                    "ORDER BY collected_at DESC, id DESC LIMIT 1",
                    (account_id, since),
                ).fetchone()
                rows = conn.execute(
                    "SELECT * FROM account_snapshots WHERE account_id=? AND collected_at>=? "
                    "ORDER BY collected_at ASC, id ASC",
                    (account_id, since),
                ).fetchall()
                return ([dict(baseline)] if baseline else []) + [dict(row) for row in rows]
            if limit is None:
                rows = conn.execute(
                    "SELECT * FROM account_snapshots WHERE account_id=? "
                    "ORDER BY collected_at ASC, id ASC",
                    (account_id,),
                ).fetchall()
                return [dict(row) for row in rows]
            rows = conn.execute(
                "SELECT * FROM ("
                "  SELECT * FROM account_snapshots WHERE account_id=? "
                "  ORDER BY collected_at DESC, id DESC LIMIT ?"
                ") ORDER BY collected_at ASC, id ASC",
                (account_id, limit),
            ).fetchall()
            return [dict(row) for row in rows]

    def account_histories(self) -> dict[int, list[dict]]:
        """批量读取全部账号粉丝历史，供静态 PWA 导出。"""
        histories: dict[int, list[dict]] = {}
        with closing(self.connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM account_snapshots ORDER BY account_id, collected_at ASC, id ASC"
            ).fetchall()
        for row in rows:
            snap = {key: row[key] for key in _ACCOUNT_SNAPSHOT_FIELDS}
            histories.setdefault(int(snap["account_id"]), []).append(snap)
        return histories

    # ---------------- 作品与快照 ----------------

    def upsert_video(self, account_id: int, video: dict) -> int:
        stamp = timeutil.now_iso()
        with closing(self.connect()) as conn:
            row = conn.execute(
                "SELECT id FROM videos WHERE aweme_id=?", (video["aweme_id"],)
            ).fetchone()
            if row:
                conn.execute(
                    "UPDATE videos SET title=?, cover_url=?, share_url=?, create_time=?, "
                    "duration_ms=?, is_top=?, last_seen_at=? WHERE id=?",
                    (
                        video.get("title") or "",
                        video.get("cover_url") or "",
                        video.get("share_url") or "",
                        int(video["create_time"]),
                        int(video.get("duration_ms") or 0),
                        1 if video.get("is_top") else 0,
                        stamp,
                        row["id"],
                    ),
                )
                conn.commit()
                return int(row["id"])
            cur = conn.execute(
                "INSERT INTO videos (account_id, aweme_id, title, cover_url, share_url, "
                "create_time, duration_ms, is_top, first_seen_at, last_seen_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    account_id,
                    video["aweme_id"],
                    video.get("title") or "",
                    video.get("cover_url") or "",
                    video.get("share_url") or "",
                    int(video["create_time"]),
                    int(video.get("duration_ms") or 0),
                    1 if video.get("is_top") else 0,
                    stamp,
                    stamp,
                ),
            )
            conn.commit()
            return int(cur.lastrowid)

    def insert_snapshot(self, video_id: int, run_id: int, stats: dict) -> int:
        with closing(self.connect()) as conn:
            cur = conn.execute(
                "INSERT OR IGNORE INTO snapshots "
                "(video_id, run_id, collected_at, play_count, digg_count, comment_count, "
                " share_count, collect_count, play_visible, source) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    video_id,
                    run_id,
                    timeutil.now_iso(),
                    int(stats.get("play_count") or 0),
                    int(stats.get("digg_count") or 0),
                    int(stats.get("comment_count") or 0),
                    int(stats.get("share_count") or 0),
                    int(stats.get("collect_count") or 0),
                    1 if stats.get("play_visible") else 0,
                    stats.get("source") or FOLLOWER_EXACT_SOURCE,
                ),
            )
            self._prune_snapshots(conn, video_id)
            conn.commit()
            return int(cur.lastrowid)

    @staticmethod
    def _prune_snapshots(conn: sqlite3.Connection, video_id: int,
                         keep: int = MAX_SNAPSHOTS_PER_VIDEO) -> int:
        cursor = conn.execute(
            "DELETE FROM snapshots WHERE video_id=? AND id NOT IN ("
            "  SELECT id FROM snapshots WHERE video_id=? "
            "  ORDER BY collected_at DESC, id DESC LIMIT ?)",
            (video_id, video_id, max(1, int(keep))),
        )
        return int(cursor.rowcount or 0)

    def prune_video_snapshots(self, video_id: int,
                              keep: int = MAX_SNAPSHOTS_PER_VIDEO) -> int:
        with closing(self.connect()) as conn:
            removed = self._prune_snapshots(conn, video_id, keep)
            conn.commit()
            return removed

    def get_video(self, aweme_id: str) -> dict | None:
        with closing(self.connect()) as conn:
            row = conn.execute("SELECT * FROM videos WHERE aweme_id=?", (aweme_id,)).fetchone()
            return dict(row) if row else None

    def videos(self, account_id: int | None = None) -> list[dict]:
        sql = "SELECT * FROM videos"
        params: tuple = ()
        if account_id is not None:
            sql += " WHERE account_id=?"
            params = (account_id,)
        sql += " ORDER BY account_id, create_time DESC, id DESC"
        with closing(self.connect()) as conn:
            return [dict(row) for row in conn.execute(sql, params).fetchall()]

    def latest_videos(self, account_id: int, limit: int | None = 3) -> list[dict]:
        """按发布时间倒序取作品，附带最近两条快照用于算增量。

        limit=None 时返回该账号全部在库作品，供账号详情逐条下钻。
        快照用窗口函数一次批量取出，避免按作品逐条查询造成 N+1。
        """
        sql = (
            "SELECT * FROM videos WHERE account_id=? "
            "ORDER BY create_time DESC, id DESC"
        )
        params: list = [account_id]
        if limit is not None:
            sql += " LIMIT ?"
            params.append(max(0, int(limit)))
        with closing(self.connect()) as conn:
            videos = [dict(row) for row in conn.execute(sql, tuple(params)).fetchall()]
            if not videos:
                return []

            selected_sql = (
                "SELECT id FROM videos WHERE account_id=? "
                "ORDER BY create_time DESC, id DESC"
            )
            selected_params: list = [account_id]
            if limit is not None:
                selected_sql += " LIMIT ?"
                selected_params.append(max(0, int(limit)))
            rows = conn.execute(
                "WITH selected AS (" + selected_sql + "), "
                "ranked AS ("
                "  SELECT s.*, "
                "         ROW_NUMBER() OVER (PARTITION BY s.video_id "
                "           ORDER BY s.collected_at DESC, s.id DESC) AS rn, "
                "         COUNT(*) OVER (PARTITION BY s.video_id) AS snapshot_count "
                "  FROM snapshots s JOIN selected ON selected.id = s.video_id"
                ") SELECT * FROM ranked WHERE rn <= 2 ORDER BY video_id, rn",
                tuple(selected_params),
            ).fetchall()

        by_video: dict[int, dict] = {}
        for row in rows:
            item = dict(row)
            video_id = int(item["video_id"])
            item.pop("rn", None)
            snapshot_count = int(item.pop("snapshot_count", 0) or 0)
            entry = by_video.setdefault(video_id, {"latest": None, "previous": None,
                                                   "snapshot_count": snapshot_count})
            entry["snapshot_count"] = snapshot_count
            if entry["latest"] is None:
                entry["latest"] = item
            elif entry["previous"] is None:
                entry["previous"] = item

        for video in videos:
            entry = by_video.get(int(video["id"]), {})
            video["latest"] = entry.get("latest")
            video["previous"] = entry.get("previous")
            video["snapshot_count"] = entry.get("snapshot_count", 0)
        return videos

    def video_ids_for_account(self, account_id: int) -> list[str]:
        with closing(self.connect()) as conn:
            return [
                str(row["aweme_id"])
                for row in conn.execute(
                    "SELECT aweme_id FROM videos WHERE account_id=?", (account_id,)
                ).fetchall()
            ]

    def video_snapshots(self, aweme_id: str, limit: int | None = 300,
                        since: str | None = None) -> list[dict]:
        """按时间正序返回作品快照；limit 取最新 N 条，since 带窗口前基线。"""
        join = "SELECT s.* FROM snapshots s JOIN videos v ON v.id=s.video_id WHERE v.aweme_id=?"
        with closing(self.connect()) as conn:
            if since:
                baseline = conn.execute(
                    f"{join} AND s.collected_at<? "
                    "ORDER BY s.collected_at DESC, s.id DESC LIMIT 1",
                    (aweme_id, since),
                ).fetchone()
                rows = conn.execute(
                    f"{join} AND s.collected_at>=? ORDER BY s.collected_at ASC, s.id ASC",
                    (aweme_id, since),
                ).fetchall()
                return ([dict(baseline)] if baseline else []) + [dict(row) for row in rows]
            if limit is None:
                rows = conn.execute(
                    f"{join} ORDER BY s.collected_at ASC, s.id ASC", (aweme_id,)
                ).fetchall()
                return [dict(row) for row in rows]
            rows = conn.execute(
                "SELECT * FROM ("
                f"  {join} ORDER BY s.collected_at DESC, s.id DESC LIMIT ?"
                ") ORDER BY collected_at ASC, id ASC",
                (aweme_id, limit),
            ).fetchall()
            return [dict(row) for row in rows]

    def video_histories(self) -> dict[str, list[dict]]:
        """批量读取全部作品历史，供静态 PWA 导出。"""
        histories: dict[str, list[dict]] = {}
        with closing(self.connect()) as conn:
            rows = conn.execute(
                "SELECT v.aweme_id, s.* FROM snapshots s JOIN videos v ON v.id=s.video_id "
                "ORDER BY s.video_id, s.collected_at ASC, s.id ASC"
            ).fetchall()
        for row in rows:
            snap = {key: row[key] for key in _SNAPSHOT_FIELDS}
            histories.setdefault(str(row["aweme_id"]), []).append(snap)
        return histories

    # ---------------- 小红书 ----------------

    @staticmethod
    def _xhs_note_row(row: sqlite3.Row | dict) -> dict:
        item = dict(row)
        for key in ("image_urls", "tags"):
            try:
                item[key] = json.loads(item.get(key) or "[]")
            except (TypeError, ValueError):
                item[key] = []
        return item

    def upsert_xhs_account(self, profile: dict, enabled: bool | None = None) -> dict:
        """按 user_id 新增/更新小红书账号资料。

        更新时只覆盖调用方明确给出的非空资料和数字；只传 user_id 的
        `xhs-add` 不会把已采集到的昵称、粉丝数清空。
        """
        user_id = str(profile.get("user_id") or "").strip().lower()
        if not user_id:
            raise ValueError("小红书 user_id 不能为空")
        profile_url = str(profile.get("profile_url") or "").strip() or (
            f"https://www.xiaohongshu.com/user/profile/{user_id}"
        )

        def text(key: str) -> str | None:
            if key not in profile:
                return None
            value = str(profile.get(key) or "").strip()
            return value or None

        def number(key: str) -> int | None:
            if key not in profile or profile.get(key) is None:
                return None
            return int(profile.get(key) or 0)

        enabled_value = None if enabled is None else (1 if enabled else 0)
        counts = (
            number("follower_count"),
            number("following_count"),
            number("liked_count"),
            number("collected_count"),
            number("liked_collected_count"),
            number("posted_count"),
        )
        with closing(self.connect()) as conn:
            row = conn.execute(
                "SELECT * FROM xhs_accounts WHERE user_id=?", (user_id,)
            ).fetchone()
            if row:
                conn.execute(
                    "UPDATE xhs_accounts SET "
                    "red_id=COALESCE(NULLIF(?, ''), red_id), "
                    "nickname=COALESCE(NULLIF(?, ''), nickname), "
                    "avatar_url=COALESCE(NULLIF(?, ''), avatar_url), "
                    "profile_url=?, "
                    "description=COALESCE(NULLIF(?, ''), description), "
                    "ip_location=COALESCE(NULLIF(?, ''), ip_location), "
                    "enabled=COALESCE(?, enabled), "
                    "follower_count=COALESCE(?, follower_count), "
                    "following_count=COALESCE(?, following_count), "
                    "liked_count=COALESCE(?, liked_count), "
                    "collected_count=COALESCE(?, collected_count), "
                    "liked_collected_count=COALESCE(?, liked_collected_count), "
                    "posted_count=COALESCE(?, posted_count) WHERE id=?",
                    (
                        text("red_id"), text("nickname"), text("avatar_url"),
                        profile_url, text("description"), text("ip_location"),
                        enabled_value, *counts, int(row["id"]),
                    ),
                )
                account_id = int(row["id"])
            else:
                cur = conn.execute(
                    "INSERT INTO xhs_accounts (red_id, nickname, avatar_url, profile_url, "
                    "description, ip_location, enabled, follower_count, following_count, "
                    "liked_count, collected_count, liked_collected_count, posted_count, "
                    "user_id, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        text("red_id") or "", text("nickname") or "",
                        text("avatar_url") or "", profile_url,
                        text("description") or "", text("ip_location") or "",
                        1 if enabled_value is None else enabled_value,
                        *[0 if value is None else value for value in counts],
                        user_id, timeutil.now_iso(),
                    ),
                )
                account_id = int(cur.lastrowid)
            conn.commit()
            item = conn.execute(
                "SELECT * FROM xhs_accounts WHERE id=?", (account_id,)
            ).fetchone()
            return dict(item)

    def get_xhs_account(self, account_id: int) -> dict | None:
        with closing(self.connect()) as conn:
            row = conn.execute(
                "SELECT * FROM xhs_accounts WHERE id=?", (int(account_id),)
            ).fetchone()
            return dict(row) if row else None

    def list_xhs_accounts(self, enabled_only: bool = False) -> list[dict]:
        sql = (
            "SELECT a.*, COUNT(n.id) AS note_count "
            "FROM xhs_accounts a LEFT JOIN xhs_notes n ON n.account_id=a.id"
        )
        if enabled_only:
            sql += " WHERE a.enabled=1"
        sql += " GROUP BY a.id ORDER BY a.id ASC"
        with closing(self.connect()) as conn:
            return [dict(row) for row in conn.execute(sql).fetchall()]

    def delete_xhs_account(self, account_id: int) -> bool:
        with closing(self.connect()) as conn:
            account_id = int(account_id)
            # 兼容早期 xhs_notes 无外键的库，显式清理归属数据。
            conn.execute("DELETE FROM xhs_notes WHERE account_id=?", (account_id,))
            conn.execute(
                "DELETE FROM xhs_account_snapshots WHERE account_id=?", (account_id,)
            )
            cur = conn.execute("DELETE FROM xhs_accounts WHERE id=?", (account_id,))
            conn.commit()
            return cur.rowcount > 0

    def update_xhs_account_result(self, account_id: int, status: str,
                                  error: str = "") -> None:
        with closing(self.connect()) as conn:
            conn.execute(
                "UPDATE xhs_accounts SET last_collected_at=?, last_status=?, last_error=? "
                "WHERE id=?",
                (timeutil.now_iso(), status, error[:1000], int(account_id)),
            )
            conn.commit()

    def set_xhs_account_enabled(self, account_id: int, enabled: bool) -> bool:
        with closing(self.connect()) as conn:
            cur = conn.execute(
                "UPDATE xhs_accounts SET enabled=? WHERE id=?",
                (1 if enabled else 0, int(account_id)),
            )
            conn.commit()
            return cur.rowcount > 0

    def insert_xhs_account_snapshot(self, account_id: int, run_id: int | None,
                                    profile: dict) -> int:
        with closing(self.connect()) as conn:
            cur = conn.execute(
                "INSERT OR IGNORE INTO xhs_account_snapshots "
                "(account_id, run_id, collected_at, follower_count, following_count, "
                " liked_count, collected_count, liked_collected_count, posted_count, source) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    int(account_id),
                    run_id,
                    timeutil.now_iso(),
                    int(profile.get("follower_count") or 0),
                    int(profile.get("following_count") or 0),
                    int(profile.get("liked_count") or 0),
                    int(profile.get("collected_count") or 0),
                    int(profile.get("liked_collected_count") or 0),
                    int(profile.get("posted_count") or 0),
                    "xhs_web",
                ),
            )
            conn.commit()
            return int(cur.lastrowid) if cur.rowcount else 0

    def xhs_account_snapshots(self, account_id: int, limit: int | None = 300) -> list[dict]:
        sql = "SELECT * FROM xhs_account_snapshots WHERE account_id=?"
        params: list = [int(account_id)]
        if limit is not None:
            sql = ("SELECT * FROM ("
                   "  SELECT * FROM xhs_account_snapshots WHERE account_id=? "
                   "  ORDER BY collected_at DESC, id DESC LIMIT ?"
                   ") ORDER BY collected_at ASC, id ASC")
            params.append(max(0, int(limit)))
        else:
            sql += " ORDER BY collected_at ASC, id ASC"
        with closing(self.connect()) as conn:
            return [dict(row) for row in conn.execute(sql, tuple(params)).fetchall()]

    def upsert_xhs_query(self, query: str, query_type: str = "keyword",
                         max_notes: int = 20, enabled: bool = True) -> dict:
        text = str(query or "").strip()
        kind = str(query_type or "").strip().lower()
        if kind in ("tag", "topic", "话题") or text.startswith("#"):
            kind = "tag"
            text = "#" + text.lstrip("#").strip()
        else:
            kind = "keyword"
        if not text:
            raise ValueError("关键词不能为空")
        with closing(self.connect()) as conn:
            row = conn.execute(
                "SELECT * FROM xhs_queries WHERE query=? AND query_type=?", (text, kind)
            ).fetchone()
            if row:
                conn.execute(
                    "UPDATE xhs_queries SET max_notes=?, enabled=? WHERE id=?",
                    (max(1, int(max_notes)), 1 if enabled else 0, row["id"]),
                )
                query_id = int(row["id"])
            else:
                cur = conn.execute(
                    "INSERT INTO xhs_queries (query, query_type, enabled, max_notes, created_at) "
                    "VALUES (?,?,?,?,?)",
                    (text, kind, 1 if enabled else 0, max(1, int(max_notes)), timeutil.now_iso()),
                )
                query_id = int(cur.lastrowid)
            conn.commit()
            item = conn.execute("SELECT * FROM xhs_queries WHERE id=?", (query_id,)).fetchone()
            return dict(item)

    def list_xhs_queries(self, enabled_only: bool = False) -> list[dict]:
        sql = (
            "SELECT q.*, COUNT(h.note_id) AS note_count "
            "FROM xhs_queries q LEFT JOIN xhs_note_hits h ON h.query_id=q.id"
        )
        if enabled_only:
            sql += " WHERE q.enabled=1"
        sql += " GROUP BY q.id ORDER BY q.id ASC"
        with closing(self.connect()) as conn:
            return [dict(row) for row in conn.execute(sql).fetchall()]

    def get_xhs_query(self, query_id: int) -> dict | None:
        with closing(self.connect()) as conn:
            row = conn.execute("SELECT * FROM xhs_queries WHERE id=?", (query_id,)).fetchone()
            return dict(row) if row else None

    def delete_xhs_query(self, query_id: int) -> bool:
        with closing(self.connect()) as conn:
            cur = conn.execute("DELETE FROM xhs_queries WHERE id=?", (query_id,))
            conn.commit()
            return cur.rowcount > 0

    def update_xhs_query_result(self, query_id: int, status: str, error: str = "") -> None:
        with closing(self.connect()) as conn:
            conn.execute(
                "UPDATE xhs_queries SET last_collected_at=?, last_status=?, last_error=? WHERE id=?",
                (timeutil.now_iso(), status, error[:1000], query_id),
            )
            conn.commit()

    def upsert_xhs_note(self, note: dict) -> str:
        """写入/更新笔记实体；列表卡片与详情合并时保留已有完整字段。"""
        note_id = str(note.get("note_id") or "").strip()
        if not note_id:
            raise ValueError("note_id 不能为空")
        raw_account_id = note.get("account_id")
        account_id = int(raw_account_id) if raw_account_id not in (None, "") else None
        stamp = timeutil.now_iso()
        incoming_images = list(dict.fromkeys(str(x) for x in (note.get("image_urls") or []) if x))
        incoming_tags = list(dict.fromkeys(str(x) for x in (note.get("tags") or []) if x))
        with closing(self.connect()) as conn:
            row = conn.execute("SELECT * FROM xhs_notes WHERE note_id=?", (note_id,)).fetchone()
            if row:
                current = self._xhs_note_row(row)
                images = list(dict.fromkeys(current["image_urls"] + incoming_images))
                tags = list(dict.fromkeys(current["tags"] + incoming_tags))
                conn.execute(
                    "UPDATE xhs_notes SET account_id=COALESCE(?, account_id), "
                    "title=?, content=?, author_id=?, author_name=?, "
                    "author_avatar=?, create_time=?, note_type=?, cover_url=?, share_url=?, "
                    "image_urls=?, video_url=?, tags=?, last_seen_at=? WHERE note_id=?",
                    (
                        account_id,
                        note.get("title") or current.get("title") or "",
                        note.get("content") or current.get("content") or "",
                        note.get("author_id") or current.get("author_id") or "",
                        note.get("author_name") or current.get("author_name") or "",
                        note.get("author_avatar") or current.get("author_avatar") or "",
                        int(note.get("create_time") or current.get("create_time") or 0),
                        note.get("note_type") or current.get("note_type") or "normal",
                        note.get("cover_url") or current.get("cover_url") or "",
                        note.get("share_url") or current.get("share_url") or "",
                        json.dumps(images, ensure_ascii=False),
                        note.get("video_url") or current.get("video_url") or "",
                        json.dumps(tags, ensure_ascii=False),
                        stamp,
                        note_id,
                    ),
                )
            else:
                conn.execute(
                    "INSERT INTO xhs_notes (note_id, account_id, title, content, author_id, "
                    "author_name, author_avatar, create_time, note_type, cover_url, share_url, "
                    "image_urls, video_url, tags, first_seen_at, last_seen_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        note_id,
                        account_id,
                        note.get("title") or "",
                        note.get("content") or "",
                        note.get("author_id") or "",
                        note.get("author_name") or "",
                        note.get("author_avatar") or "",
                        int(note.get("create_time") or 0),
                        note.get("note_type") or "normal",
                        note.get("cover_url") or "",
                        note.get("share_url") or "",
                        json.dumps(incoming_images, ensure_ascii=False),
                        note.get("video_url") or "",
                        json.dumps(incoming_tags, ensure_ascii=False),
                        stamp,
                        stamp,
                    ),
                )
            conn.commit()
        return note_id

    def link_xhs_note(self, query_id: int, note_id: str) -> None:
        stamp = timeutil.now_iso()
        with closing(self.connect()) as conn:
            conn.execute(
                "INSERT INTO xhs_note_hits (query_id, note_id, first_seen_at, last_seen_at) "
                "VALUES (?,?,?,?) ON CONFLICT(query_id, note_id) DO UPDATE SET last_seen_at=excluded.last_seen_at",
                (query_id, note_id, stamp, stamp),
            )
            conn.commit()

    def insert_xhs_note_snapshot(self, note_id: str, run_id: int | None, stats: dict) -> int:
        with closing(self.connect()) as conn:
            cur = conn.execute(
                "INSERT OR IGNORE INTO xhs_note_snapshots "
                "(note_id, run_id, collected_at, liked_count, collected_count, "
                " comment_count, share_count, source) VALUES (?,?,?,?,?,?,?,?)",
                (
                    note_id,
                    run_id,
                    timeutil.now_iso(),
                    int(stats.get("liked_count") or 0),
                    int(stats.get("collected_count") or 0),
                    int(stats.get("comment_count") or 0),
                    int(stats.get("share_count") or 0),
                    stats.get("source") or "xhs_web",
                ),
            )
            self._prune_xhs_snapshots(conn, note_id)
            conn.commit()
            return int(cur.lastrowid) if cur.rowcount else 0

    @staticmethod
    def _prune_xhs_snapshots(conn: sqlite3.Connection, note_id: str,
                             keep: int = MAX_SNAPSHOTS_PER_VIDEO) -> int:
        cursor = conn.execute(
            "DELETE FROM xhs_note_snapshots WHERE note_id=? AND id NOT IN ("
            "  SELECT id FROM xhs_note_snapshots WHERE note_id=? "
            "  ORDER BY collected_at DESC, id DESC LIMIT ?)",
            (note_id, note_id, max(1, int(keep))),
        )
        return int(cursor.rowcount or 0)

    def xhs_notes(self, query_id: int | None = None, limit: int = 200,
                  account_id: int | None = None) -> list[dict]:
        """按发布时间倒序返回笔记，附带最近两条互动快照。"""
        with closing(self.connect()) as conn:
            if account_id is not None:
                rows = conn.execute(
                    "SELECT * FROM xhs_notes WHERE account_id=? "
                    "ORDER BY create_time DESC, id DESC LIMIT ?",
                    (int(account_id), max(0, int(limit))),
                ).fetchall()
            elif query_id is not None:
                rows = conn.execute(
                    "SELECT n.* FROM xhs_notes n JOIN xhs_note_hits h ON h.note_id=n.note_id "
                    "WHERE h.query_id=? ORDER BY n.create_time DESC, n.id DESC LIMIT ?",
                    (query_id, max(0, int(limit))),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM xhs_notes ORDER BY create_time DESC, id DESC LIMIT ?",
                    (max(0, int(limit)),),
                ).fetchall()
            notes = [self._xhs_note_row(row) for row in rows]
            note_ids = [str(note["note_id"]) for note in notes]
            snaps: dict[str, list[dict]] = {}
            counts: dict[str, int] = {}
            if note_ids:
                placeholders = ",".join("?" for _ in note_ids)
                for row in conn.execute(
                    f"SELECT * FROM xhs_note_snapshots WHERE note_id IN ({placeholders}) "
                    "ORDER BY note_id, collected_at DESC, id DESC",
                    tuple(note_ids),
                ).fetchall():
                    snap = {key: row[key] for key in _XHS_SNAPSHOT_FIELDS}
                    snaps.setdefault(str(row["note_id"]), []).append(snap)
                for row in conn.execute(
                    f"SELECT note_id, COUNT(*) AS snapshot_count FROM xhs_note_snapshots "
                    f"WHERE note_id IN ({placeholders}) GROUP BY note_id",
                    tuple(note_ids),
                ).fetchall():
                    counts[str(row["note_id"])] = int(row["snapshot_count"] or 0)
        for note in notes:
            history = snaps.get(str(note["note_id"]), [])
            note["latest"] = history[0] if history else None
            note["previous"] = history[1] if len(history) > 1 else None
            note["snapshot_count"] = counts.get(str(note["note_id"]), 0)
        return notes

    def xhs_note_snapshots(self, note_id: str, limit: int | None = 300,
                           since: str | None = None) -> list[dict]:
        with closing(self.connect()) as conn:
            if since:
                baseline = conn.execute(
                    "SELECT * FROM xhs_note_snapshots WHERE note_id=? AND collected_at<? "
                    "ORDER BY collected_at DESC, id DESC LIMIT 1",
                    (note_id, since),
                ).fetchone()
                rows = conn.execute(
                    "SELECT * FROM xhs_note_snapshots WHERE note_id=? AND collected_at>=? "
                    "ORDER BY collected_at ASC, id ASC",
                    (note_id, since),
                ).fetchall()
                return ([dict(baseline)] if baseline else []) + [dict(row) for row in rows]
            if limit is None:
                rows = conn.execute(
                    "SELECT * FROM xhs_note_snapshots WHERE note_id=? "
                    "ORDER BY collected_at ASC, id ASC",
                    (note_id,),
                ).fetchall()
                return [dict(row) for row in rows]
            rows = conn.execute(
                "SELECT * FROM ("
                "  SELECT * FROM xhs_note_snapshots WHERE note_id=? "
                "  ORDER BY collected_at DESC, id DESC LIMIT ?"
                ") ORDER BY collected_at ASC, id ASC",
                (note_id, max(0, int(limit))),
            ).fetchall()
            return [dict(row) for row in rows]

    def xhs_stats(self) -> dict:
        with closing(self.connect()) as conn:
            return {
                "accounts": conn.execute("SELECT COUNT(*) FROM xhs_accounts").fetchone()[0],
                "notes": conn.execute("SELECT COUNT(*) FROM xhs_notes").fetchone()[0],
                "snapshots": conn.execute(
                    "SELECT COUNT(*) FROM xhs_note_snapshots"
                ).fetchone()[0],
                "account_snapshots": conn.execute(
                    "SELECT COUNT(*) FROM xhs_account_snapshots"
                ).fetchone()[0],
            }

    # ---------------- 汇总 ----------------

    def stats(self) -> dict:
        with closing(self.connect()) as conn:
            accounts = conn.execute(
                "SELECT COUNT(*) FROM accounts WHERE enabled=1"
            ).fetchone()[0]
            videos = conn.execute("SELECT COUNT(*) FROM videos").fetchone()[0]
            snapshots = conn.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0]
            last = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
            xhs_accounts = conn.execute("SELECT COUNT(*) FROM xhs_accounts").fetchone()[0]
            xhs_notes = conn.execute("SELECT COUNT(*) FROM xhs_notes").fetchone()[0]
            xhs_snapshots = conn.execute(
                "SELECT COUNT(*) FROM xhs_note_snapshots"
            ).fetchone()[0]
        return {
            "accounts": accounts,
            "videos": videos,
            "snapshots": snapshots,
            "xhs_accounts": xhs_accounts,
            "xhs_notes": xhs_notes,
            "xhs_snapshots": xhs_snapshots,
            "last_run": dict(last) if last else None,
        }

    def dashboard(self, top_n: int = 3) -> list[dict]:
        """一次连接批量加载面板数据，避免账号/作品维度 N+1 查询。"""
        top_n = max(0, int(top_n))
        with closing(self.connect()) as conn:
            accounts = [dict(row) for row in conn.execute(
                "SELECT * FROM accounts ORDER BY id ASC"
            ).fetchall()]
            if not accounts:
                return []

            videos = [dict(row) for row in conn.execute(
                "SELECT * FROM ("
                "  SELECT v.*, ROW_NUMBER() OVER ("
                "    PARTITION BY account_id ORDER BY create_time DESC, id DESC"
                "  ) AS rank FROM videos v"
                ") WHERE rank<=? ORDER BY account_id, rank",
                (top_n,),
            ).fetchall()]
            video_ids = [int(video["id"]) for video in videos]
            snapshot_rows: list[sqlite3.Row] = []
            snapshot_counts: dict[int, int] = {}
            for offset in range(0, len(video_ids), 400):
                batch = video_ids[offset:offset + 400]
                placeholders = ",".join("?" for _ in batch)
                snapshot_rows.extend(conn.execute(
                    "SELECT * FROM ("
                    "  SELECT s.*, ROW_NUMBER() OVER ("
                    "    PARTITION BY video_id ORDER BY collected_at DESC, id DESC"
                    "  ) AS rank FROM snapshots s "
                    f"  WHERE video_id IN ({placeholders})"
                    ") WHERE rank<=2 ORDER BY video_id, rank",
                    batch,
                ).fetchall())
                snapshot_counts.update({
                    int(row["video_id"]): int(row["snapshot_count"])
                    for row in conn.execute(
                        "SELECT video_id, COUNT(*) AS snapshot_count FROM snapshots "
                        f"WHERE video_id IN ({placeholders}) GROUP BY video_id",
                        batch,
                    ).fetchall()
                })
            follower_rows = conn.execute(
                "SELECT * FROM ("
                "  SELECT a.*, ROW_NUMBER() OVER ("
                "    PARTITION BY account_id ORDER BY collected_at DESC, id DESC"
                "  ) AS rank FROM account_snapshots a"
                ") WHERE rank<=2 ORDER BY account_id, rank"
            ).fetchall()
            follower_counts = {
                int(row["account_id"]): int(row["snapshot_count"])
                for row in conn.execute(
                    "SELECT account_id, COUNT(*) AS snapshot_count FROM account_snapshots "
                    "GROUP BY account_id"
                ).fetchall()
            }

        videos_by_account: dict[int, list[dict]] = {}
        videos_by_id: dict[int, dict] = {}
        for video in videos:
            video.pop("rank", None)
            video["latest"] = None
            video["previous"] = None
            video["snapshot_count"] = snapshot_counts.get(int(video["id"]), 0)
            videos_by_id[int(video["id"])] = video
            videos_by_account.setdefault(int(video["account_id"]), []).append(video)
        for row in snapshot_rows:
            video = videos_by_id[int(row["video_id"])]
            snap = {key: row[key] for key in _SNAPSHOT_FIELDS}
            if row["rank"] == 1:
                video["latest"] = snap
            elif row["rank"] == 2:
                video["previous"] = snap

        followers_by_account: dict[int, list[dict]] = {}
        for row in follower_rows:
            snaps = followers_by_account.setdefault(int(row["account_id"]), [])
            snaps.append({key: row[key] for key in _ACCOUNT_SNAPSHOT_FIELDS})

        for account in accounts:
            account_id = int(account["id"])
            account["videos"] = videos_by_account.get(account_id, [])
            snaps = followers_by_account.get(account_id, [])
            account["followers"] = {
                "latest": snaps[0] if snaps else None,
                "previous": snaps[1] if len(snaps) > 1 else None,
                "snapshot_count": follower_counts.get(account_id, 0),
            }
        return accounts

    # ---------------- 告警记录 ----------------

    def recent_alert_keys(self, cutoff_iso: str, keys: list[str]) -> set[str]:
        if not keys:
            return set()
        with closing(self.connect()) as conn:
            rows = conn.execute(
                "SELECT alert_key FROM alert_log WHERE sent_at>=? AND alert_key IN (%s)"
                % ",".join("?" for _ in keys),
                (cutoff_iso, *keys),
            ).fetchall()
            return {str(row["alert_key"]) for row in rows}

    def record_alerts(self, items: list[dict], channel: str) -> None:
        if not items:
            return
        stamp = timeutil.now_iso()
        with closing(self.connect()) as conn:
            for item in items:
                conn.execute(
                    "INSERT INTO alert_log (alert_key, sent_at, channel, severity) VALUES (?,?,?,?)",
                    (
                        str(item.get("id") or item.get("type") or "anomaly"),
                        stamp,
                        channel,
                        str(item.get("severity") or ""),
                    ),
                )
            conn.commit()

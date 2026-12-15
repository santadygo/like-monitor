"""小红书账号采集任务：账号主页、前 N 条笔记、详情、落库与运行状态。

与抖音 CollectionManager 保持同一套「批次 + 账号 + 实体 + 快照」思路：
- 每个小红书账号是一条 xhs_accounts；
- 从账号主页 SSR 取资料和笔记卡片，取主页顺序前 N 条（默认 3）；
- 笔记实体按 note_id 去重并归属 account_id；
- 每轮为账号写一条账号快照、为每条笔记写一条互动快照，run_id 相同；
- runs.platform='xhs'。
"""
from __future__ import annotations

import threading
import traceback

from panel_metrics import config, timeutil
from panel_metrics.collect.errors import CollectorError
from panel_metrics.collect.xhs import XhsClient
from panel_metrics.db import Database

MAX_LOG_BYTES = 5 * 1024 * 1024


class XhsCollectionManager:
    """同一时间只跑一个 XHS 任务；Web 后台与 CLI 共用 collect_once。"""

    def __init__(self, cfg: dict, db: Database, client_factory=None):
        self.cfg = cfg
        self.db = db
        self.client_factory = client_factory or XhsClient
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self.running = False
        self.run_id: int | None = None
        self.started_at: str | None = None
        self.progress = ""
        self.message = ""
        self.last_result: dict | None = None
        self.logs: list[str] = []
        self.log_path = config.resolve(
            cfg.get("xhs_log_path") or "data/logs/xhs_collect.log"
        )

    def status(self) -> dict:
        with self._lock:
            return {
                "platform": "xhs",
                "running": self.running,
                "run_id": self.run_id,
                "started_at": self.started_at,
                "progress": self.progress,
                "message": self.message,
                "last_result": self.last_result,
                "log_file": self.log_path.name,
            }

    def start(self, account_id: int | None = None, trigger: str = "manual",
              with_detail: bool = True, limit: int | None = None) -> tuple[bool, str]:
        try:
            self._accounts(account_id)
        except CollectorError as exc:
            return False, str(exc)
        if not config.read_xhs_cookie(self.cfg):
            return False, "缺少小红书 Cookie：请配置 data/xhs_cookie.txt 或 ~/.xhs_cookie"
        with self._lock:
            if self.running:
                return False, "已有小红书采集任务在运行"
            self.running = True
            self.started_at = timeutil.now_iso()
            self.progress = "准备中"
            self.message = ""
            self._thread = threading.Thread(
                target=self._run,
                args=(account_id, trigger, with_detail, limit),
                daemon=True,
            )
            self._thread.start()
        return True, "已开始小红书账号采集"

    def _run(self, account_id: int | None, trigger: str, with_detail: bool,
             limit: int | None) -> None:
        try:
            self.collect_once(
                account_id=account_id, trigger=trigger,
                with_detail=with_detail, limit=limit,
            )
        except Exception as exc:
            self.message = f"{type(exc).__name__}: {exc}"
            self.progress = "失败"
            self._log("小红书采集批次异常：\n" + traceback.format_exc())
            if self.run_id:
                try:
                    self.db.finish_run(self.run_id, "error", 0, 0, self.message)
                except Exception:
                    pass
        finally:
            with self._lock:
                self.running = False

    def _log(self, message: str) -> None:
        line = f"{timeutil.now():%Y-%m-%d %H:%M:%S} {message}"
        print(line, flush=True)
        self.logs.append(line)
        if len(self.logs) > 300:
            del self.logs[:-300]
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            if self.log_path.exists() and self.log_path.stat().st_size > MAX_LOG_BYTES:
                old = self.log_path.with_suffix(self.log_path.suffix + ".1")
                if old.exists():
                    old.unlink()
                self.log_path.rename(old)
            with self.log_path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError:
            pass

    def _accounts(self, account_id: int | None) -> list[dict]:
        accounts = self.db.list_xhs_accounts(enabled_only=True)
        if account_id is not None:
            accounts = [item for item in accounts if int(item["id"]) == int(account_id)]
        if not accounts:
            raise CollectorError("没有可采集的小红书账号，请先执行 xhs-add <主页链接或用户 ID>")
        return accounts

    def persist(self, account: dict, profile: dict, notes: list[dict],
                run_id: int) -> dict:
        """账号资料、账号快照、笔记实体和笔记快照统一落库。"""
        account_row = self.db.upsert_xhs_account(
            {**profile, "user_id": account["user_id"], "profile_url": account["profile_url"]}
        )
        account_id = int(account_row["id"])
        self.db.insert_xhs_account_snapshot(account_id, run_id, profile)
        written = details = 0
        for note in notes:
            try:
                note["account_id"] = account_id
                note_id = self.db.upsert_xhs_note(note)
                self.db.insert_xhs_note_snapshot(note_id, run_id, note.get("stats") or {})
                written += 1
                if note.get("detail_ok"):
                    details += 1
            except Exception as exc:
                self._log(
                    f"xhs persist failed user={account.get('user_id')} "
                    f"note={note.get('note_id')} {type(exc).__name__}: {exc}"
                )
        self._log(
            f"xhs account={profile.get('nickname') or account['user_id']} "
            f"写入 {written}/{len(notes)} 条笔记，详情 {details} 条"
        )
        return {"account_id": account_id, "notes": written, "details": details}

    def collect_once(self, account_id: int | None = None, trigger: str = "cli",
                     with_detail: bool = True, limit: int | None = None) -> list[dict]:
        """同步执行一轮；CLI 和后台线程共用。"""
        self.run_id = None
        accounts = self._accounts(account_id)
        cookie = config.read_xhs_cookie(self.cfg)
        if not cookie:
            raise CollectorError(
                "缺少小红书 Cookie：请配置 data/xhs_cookie.txt 或 ~/.xhs_cookie",
                retryable=False,
            )
        note_limit = max(
            1, int(limit if limit is not None else self.cfg.get("xhs_note_limit", 3))
        )
        run_id = self.db.create_run(trigger, len(accounts), platform="xhs")
        self.run_id = run_id
        self._log(
            f"小红书账号批次 #{run_id} 开始，{len(accounts)} 个账号，"
            f"每个账号前 {note_limit} 条笔记，触发 {trigger}"
        )
        client = self.client_factory(cookie, self.cfg, logger=self._log)
        results: list[dict] = []
        ok = failed = total_notes = 0
        for index, account in enumerate(accounts, start=1):
            account_key = int(account["id"])
            user_id = str(account["user_id"])
            self.progress = f"{index}/{len(accounts)} 正在采集 {account.get('nickname') or user_id}"
            self.db.update_run_progress(run_id, self.progress)
            result = {
                "account_id": account_key,
                "user_id": user_id,
                "profile_url": account.get("profile_url"),
                "nickname": account.get("nickname") or "",
                "avatar_url": account.get("avatar_url") or "",
                "follower_count": None,
                "following_count": None,
                "liked_collected_count": None,
                "ok": False,
                "error": "",
                "notes": [],
            }
            try:
                payload = client.collect_account(
                    user_id, limit=note_limit, with_detail=with_detail
                )
                profile = payload.get("profile") or {}
                notes = payload.get("notes") or []
                result.update({
                    "nickname": profile.get("nickname") or result["nickname"],
                    "avatar_url": profile.get("avatar_url") or result["avatar_url"],
                    "follower_count": profile.get("follower_count"),
                    "following_count": profile.get("following_count"),
                    "liked_collected_count": profile.get("liked_collected_count"),
                    "notes": notes,
                })
                persisted = self.persist(account, profile, notes, run_id)
                total_notes += persisted["notes"]
                result["ok"] = True
                ok += 1
                self.db.update_xhs_account_result(account_key, "ok", "")
            except Exception as exc:
                failed += 1
                message = f"{type(exc).__name__}: {exc}"
                result["error"] = message
                self.db.update_xhs_account_result(account_key, "error", message)
                self._log(f"xhs account={account.get('nickname') or user_id} 失败：{message}")
            results.append(result)
        status = "ok" if failed == 0 else ("partial" if ok else "error")
        summary = f"成功 {ok}，失败 {failed}，笔记 {total_notes}"
        self.db.finish_run(run_id, status, ok, failed, summary)
        self.progress = f"完成：{summary}"
        self.message = summary
        self.last_result = {
            "run_id": run_id,
            "status": status,
            "ok": ok,
            "failed": failed,
            "notes": total_notes,
        }
        self._log(f"小红书账号批次 #{run_id} 结束：{summary}")
        return results

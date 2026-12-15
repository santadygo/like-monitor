"""采集任务管理：Web 与 CLI 共用的执行、持久化和完成流程。"""
from __future__ import annotations

import random
import threading
import traceback
from datetime import timedelta
from pathlib import Path

from panel_metrics import config, timeutil
from panel_metrics.collect.errors import CollectorError
from panel_metrics.collect.runner import collect_accounts
from panel_metrics.db import Database
from panel_metrics.hooks import alerts
from panel_metrics.insights import anomalies as anomalies_mod


class CollectionManager:
    """同一时间只允许一个采集任务；后台线程执行，HTTP 立即返回。"""

    def __init__(self, cfg: dict, db: Database):
        self.cfg = cfg
        self.db = db
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self.running = False
        self.syncing = False
        self.run_id: int | None = None
        self.started_at: str | None = None
        self.progress = ""
        self.message = ""
        self.logs: list[str] = []
        self.next_run_at = self._next_time()
        self._stop = threading.Event()
        recovered = self.db.recover_interrupted_runs()
        if recovered:
            self._log(f"已清理 {recovered} 个上次中断的采集批次")

    # ---------------- 状态 ----------------

    def _next_time(self) -> str:
        minutes = max(1, int(self.cfg.get("interval_minutes", 30)))
        jitter = max(0, int(self.cfg.get("jitter_minutes", 3)))
        extra = random.uniform(0, jitter) if jitter else 0
        target = timeutil.now() + timedelta(minutes=minutes, seconds=extra * 60)
        return target.isoformat(timespec="seconds")

    def schedule_next(self) -> None:
        self.next_run_at = self._next_time()

    def status(self) -> dict:
        with self._lock:
            return {
                "running": self.running,
                "run_id": self.run_id,
                "started_at": self.started_at,
                "progress": self.progress,
                "message": self.message,
                "next_run_at": self.next_run_at if bool(self.cfg.get("scheduler_enabled", True)) else None,
                "scheduler_enabled": bool(self.cfg.get("scheduler_enabled", True)),
                "collect_enabled": bool(self.cfg.get("collect_enabled", True)),
            }

    @staticmethod
    def _collect_disabled_message(cfg: dict) -> str:
        return (
            "本机采集已关闭；当前由云端 GitHub Actions 采集。"
            "如需临时启用，请把 data/config.json 的 collect_enabled 改为 true。"
            if not bool(cfg.get("collect_enabled", True))
            else ""
        )

    def begin_sync(self) -> tuple[bool, str]:
        """占住采集锁，确保同步期间不启动新采集。"""
        self._lock.acquire()
        if self.running:
            self._lock.release()
            return False, "采集运行中，请稍后再同步"
        self.syncing = True
        return True, ""

    def end_sync(self) -> None:
        self.syncing = False
        self._lock.release()

    # ---------------- 执行 ----------------

    def start(self, account_id: int | None = None, trigger: str = "manual",
              failed_only: bool = False) -> tuple[bool, str]:
        disabled = self._collect_disabled_message(self.cfg)
        if disabled:
            return False, disabled
        with self._lock:
            if self.running:
                return False, "已有采集任务在运行"
            self.running = True
            self.started_at = timeutil.now_iso()
            self.progress = "准备中"
            self.message = ""
            self._thread = threading.Thread(
                target=self._run, args=(account_id, trigger, failed_only), daemon=True
            )
            self._thread.start()
        return True, "已开始采集"

    def _log(self, message: str) -> None:
        line = f"{timeutil.now():%H:%M:%S} {message}"
        print(line, flush=True)
        self.logs.append(line)
        if len(self.logs) > 300:
            del self.logs[:-300]

    def _target_accounts(self, account_id: int | None, failed_only: bool) -> list[dict]:
        accounts = self.db.list_accounts(enabled_only=True)
        if account_id:
            accounts = [item for item in accounts if item["id"] == account_id]
        if failed_only:
            accounts = [item for item in accounts if item.get("last_status") == "error"]
        if not accounts:
            raise CollectorError("没有采集失败的账号" if failed_only else "没有可采集的账号")
        # 给每个账号附上已入库作品 ID，宽限期内旧作继续采集。
        for account in accounts:
            account["_known_video_ids"] = self.db.video_ids_for_account(int(account["id"]))
        return accounts

    def _run(self, account_id: int | None, trigger: str, failed_only: bool) -> None:
        run_id = None
        try:
            accounts = self._target_accounts(account_id, failed_only)
            run_id = self.db.create_run(trigger, len(accounts))
            with self._lock:
                self.run_id = run_id
            self._log(f"采集批次 #{run_id} 开始，{len(accounts)} 个账号，触发方式 {trigger}")
            self._execute(accounts, run_id)
        except Exception as exc:
            self.message = f"{type(exc).__name__}: {exc}"
            self.progress = "失败"
            self._log("采集批次异常：\n" + traceback.format_exc())
            if run_id:
                try:
                    self.db.finish_run(run_id, "error", 0, 0, self.message)
                except Exception:
                    pass
        finally:
            with self._lock:
                self.running = False
            self.schedule_next()

    def _execute(self, accounts: list[dict], run_id: int) -> list[dict]:
        def on_progress(index, total, account, stage):
            name = account.get("nickname") or account["sec_uid"][-10:]
            self.progress = (
                f"{index}/{total} 正在采集 {name}"
                if stage == "start"
                else f"{index}/{total} 已完成 {name}"
            )
            self.db.update_run_progress(run_id, self.progress)

        results = collect_accounts(
            accounts, self.cfg, config.read_cookie(self.cfg),
            on_progress=on_progress, log=self._log,
        )
        summary = self.persist(accounts, results, run_id)
        self.finish(run_id, summary)
        return results

    def persist(self, accounts: list[dict], results: list[dict], run_id: int) -> dict:
        """采集结果落库，Web 后台与 CLI 共用。"""
        ok = failed = follower_skipped = 0
        by_id = {int(account["id"]): account for account in accounts}
        for result in results:
            account = by_id.get(int(result["account_id"])) if result.get("account_id") is not None else None
            if not account:
                continue
            if not result.get("ok"):
                failed += 1
                self.db.update_account_result(
                    int(account["id"]), "error", result.get("error") or "采集失败"
                )
                self._log(f"账号 {account['sec_uid'][-12:]} 失败：{result.get('error')}")
                continue
            ok += 1
            self.db.update_account_result(
                int(account["id"]), "ok", "",
                nickname=result.get("nickname"), avatar_url=result.get("avatar_url"),
            )
            snapshot_id = self.db.insert_account_snapshot(int(account["id"]), run_id, result)
            if snapshot_id is None and result.get("follower_count") is not None:
                follower_skipped += 1
            for video in result.get("videos") or []:
                video_id = self.db.upsert_video(int(account["id"]), video)
                self.db.insert_snapshot(video_id, run_id, video["stats"])
            self._log(
                f"账号 {result.get('nickname') or account['sec_uid'][-12:]} 写入 "
                f"{len(result.get('videos') or [])} 条视频快照"
            )
        return {"ok": ok, "failed": failed, "follower_skipped": follower_skipped}

    def finish(self, run_id: int, summary: dict, update_status: bool = True) -> None:
        status = "ok" if summary["failed"] == 0 else ("partial" if summary["ok"] else "error")
        message = f"成功 {summary['ok']}，失败 {summary['failed']}"
        self.db.finish_run(run_id, status, summary["ok"], summary["failed"], message)
        if update_status:
            self.progress = f"完成：{message}"
            self.message = self.progress
            self._log(f"采集批次 #{run_id} 结束：{message}")
        if summary.get("follower_skipped"):
            self._log(
                f"本次 {summary['follower_skipped']} 个账号已有精确粉丝快照，已跳过兜底粉丝数据"
            )
        self._notify_alerts(run_id)

    def _notify_alerts(self, run_id: int | None = None) -> None:
        if not bool(self.cfg.get("alert_enabled", False)):
            return
        try:
            detected = anomalies_mod.detect(
                self.db, self.cfg, timeutil.now(), top_n=int(self.cfg.get("top_n", 3))
            )
            run = self.db.find_run(run_id) if run_id else None
            result = alerts.notify(self.db, self.cfg, detected, run)
            if result.get("sent"):
                self._log(result.get("message") or "已发送异常告警")
            elif result.get("ok") is False:
                self._log(f"异常告警未发送：{result.get('message') or '未知错误'}")
        except Exception as exc:
            self._log(f"异常告警发送异常：{type(exc).__name__}: {exc}")

    def collect_once(self, account_id: int | None = None, trigger: str = "cli") -> list[dict]:
        """同步采集（CLI 用），与 Web 后台共用写库实现。"""
        disabled = self._collect_disabled_message(self.cfg)
        if disabled:
            raise CollectorError(disabled)
        accounts = self._target_accounts(account_id, failed_only=False)
        run_id = self.db.create_run(trigger, len(accounts))
        try:
            results = collect_accounts(
                accounts, self.cfg, config.read_cookie(self.cfg), log=self._log
            )
            summary = self.persist(accounts, results, run_id)
            self.finish(run_id, summary, update_status=False)
            return results
        except Exception as exc:
            self.db.finish_run(run_id, "error", 0, 0, str(exc))
            raise

#!/usr/bin/env python3
"""导出公开只读 PWA 使用的静态数据。

GitHub Actions 每轮采集后把产物推到 state 分支，PWA 从公开仓读取
核心快照（data/mobile.json）与按需趋势文件（data/mobile-followers/、
data/mobile-snapshots/），不依赖电脑上的 HTTP 服务。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from panel_metrics import config, timeutil  # noqa: E402
from panel_metrics.db import Database  # noqa: E402
from panel_metrics.insights import build as build_insights  # noqa: E402
from panel_metrics.insights import (  # noqa: E402
    highlights as highlights_mod,
    rankings as rankings_mod,
    reports as reports_mod,
)
from panel_metrics.server.context import Context  # noqa: E402
from panel_metrics.server.routes.overview import overview_payload  # noqa: E402

COMPARE_WINDOWS = (1, 12, 24, 168)


class _StaticManager:
    """导出场景没有采集任务，用只读桩满足 overview 的状态查询。"""

    syncing = False

    def status(self) -> dict:
        next_run = timeutil.now().replace(minute=0, second=0, microsecond=0) + timedelta(minutes=30)
        return {
            "running": False,
            "run_id": None,
            "started_at": None,
            "progress": "",
            "message": "公开只读快照；采集由 GitHub Actions 定时执行",
            "next_run_at": next_run.isoformat(timespec="seconds"),
        }


def _write_json(path: Path, payload: dict) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
    try:
        if path.read_text(encoding="utf-8") == text:
            return path.stat().st_size
    except FileNotFoundError:
        pass
    path.write_text(text, encoding="utf-8")
    return path.stat().st_size


def _remove_stale_json(directory: Path, expected: set[str]) -> None:
    if not directory.is_dir():
        return
    for stale in directory.glob("*.json"):
        if stale.name not in expected:
            stale.unlink()


def bundle(db: Database, cfg: dict) -> tuple[dict, dict[str, dict], dict[str, dict], dict[str, dict]]:
    """返回 (核心快照, 账号粉丝文件, 作品快照文件, 账号作品文件)。

    核心 mobile.json 只保留首屏/对比/报告需要的数据；粉丝和作品趋势按
    account_id / aweme_id 单独成文件，打开趋势时再按需取。账号的全部在库
    作品也拆到 mobile-videos/{account_id}.json，避免首屏随作品数膨胀。
    """
    now = timeutil.now()
    ctx = Context(_StaticManager(), db, cfg)  # type: ignore[arg-type]
    accounts = db.dashboard(top_n=int(cfg.get("top_n", 3)))

    followers: dict[str, dict] = {}
    for account_id, history in db.account_histories().items():
        account = next((a for a in accounts if int(a["id"]) == account_id), {})
        followers[str(account_id)] = {
            "generated_at": now.isoformat(timespec="seconds"),
            "account": {
                "id": account_id,
                "nickname": account.get("nickname") or "",
                "sec_uid": account.get("sec_uid") or "",
            },
            "snapshots": history,
        }

    snapshots: dict[str, dict] = {}
    histories = db.video_histories()
    for video in db.videos():
        aweme_id = str(video["aweme_id"])
        history = histories.get(aweme_id, [])
        snapshots[aweme_id] = {
            "generated_at": now.isoformat(timespec="seconds"),
            "video": {
                **video,
                "latest": history[-1] if history else None,
                "previous": history[-2] if len(history) > 1 else None,
                "snapshot_count": len(history),
            },
            "snapshots": history,
        }

    all_videos: dict[int, list[dict]] = {}
    for payload in snapshots.values():
        video = payload["video"]
        all_videos.setdefault(int(video["account_id"]), []).append(video)
    for items in all_videos.values():
        items.sort(
            key=lambda item: (int(item.get("create_time") or 0), int(item.get("id") or 0)),
            reverse=True,
        )

    overview = overview_payload(ctx)
    for account in overview.get("accounts", []):
        account_id = int(account["id"])
        videos = all_videos.get(account_id, [])
        account["all_videos_count"] = len(videos)
        account.pop("all_videos", None)
    overview.setdefault("config", {}).update({
        "scheduler_enabled": False,
        "collect_enabled": False,
        "state_sync_on_start": False,
    })

    video_files: dict[str, dict] = {}
    for account in overview.get("accounts", []):
        account_id = int(account["id"])
        videos = all_videos.get(account_id, [])
        video_files[str(account_id)] = {
            "generated_at": now.isoformat(timespec="seconds"),
            "account": {
                "id": account_id,
                "nickname": account.get("nickname") or "",
                "sec_uid": account.get("sec_uid") or "",
            },
            "videos": videos,
            "total": len(videos),
        }

    core = {
        "schema": 2,
        "generated_at": now.isoformat(timespec="seconds"),
        "overview": overview,
        "insights": {
            "1": build_insights(db, cfg, hours=1, now=now),
            "24": build_insights(db, cfg, hours=24, now=now),
        },
        "compare": {
            str(hours): {
                key: value
                for key, value in rankings_mod.build(db, cfg, hours=hours, now=now).items()
                if key != "videos"
            }
            for hours in COMPARE_WINDOWS
        },
        "highlights": highlights_mod.build(db, cfg, now=now),
        "reports": {
            "daily": reports_mod.build(db, cfg, period="daily", now=now),
            "weekly": reports_mod.build(db, cfg, period="weekly", now=now),
        },
        # 以下映射保留为空，static-api.js 会按 id 到按需目录读取。
        "followers": {},
        "snapshots": {},
    }
    return core, followers, snapshots, video_files


def write_payload(db_path: str | Path, cfg: dict, out: str | Path) -> dict:
    """写核心 JSON + 按需趋势/作品文件，返回导出统计。"""
    db = Database(db_path)
    core, followers, snapshots, video_files = bundle(db, cfg)
    out_path = Path(out)
    core_size = _write_json(out_path, core)
    base = out_path.parent
    follower_dir = base / "mobile-followers"
    snapshot_dir = base / "mobile-snapshots"
    video_dir = base / "mobile-videos"
    follower_bytes = snapshot_bytes = video_bytes = 0
    follower_names = set()
    snapshot_names = set()
    video_names = set()
    for account_id, payload in followers.items():
        follower_names.add(f"{account_id}.json")
        follower_bytes += _write_json(follower_dir / f"{account_id}.json", payload)
    for aweme_id, payload in snapshots.items():
        safe_id = "".join(ch for ch in str(aweme_id) if ch.isalnum() or ch in "_-")
        if not safe_id:
            continue
        snapshot_names.add(f"{safe_id}.json")
        snapshot_bytes += _write_json(snapshot_dir / f"{safe_id}.json", payload)
    for account_id, payload in video_files.items():
        video_names.add(f"{account_id}.json")
        video_bytes += _write_json(video_dir / f"{account_id}.json", payload)
    _remove_stale_json(follower_dir, follower_names)
    _remove_stale_json(snapshot_dir, snapshot_names)
    _remove_stale_json(video_dir, video_names)
    return {
        "core_bytes": core_size,
        "accounts": len(core["overview"]["accounts"]),
        "follower_files": len(followers),
        "follower_bytes": follower_bytes,
        "snapshot_files": len(snapshots),
        "snapshot_bytes": snapshot_bytes,
        "video_files": len(video_files),
        "video_bytes": video_bytes,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="导出 panel-metrics 公开只读快照")
    parser.add_argument("--db", default=None)
    parser.add_argument("--out", default="data/mobile.json")
    args = parser.parse_args(argv)

    cfg = config.load_config()
    db_path = Path(args.db) if args.db else config.db_path(cfg)
    if not db_path.exists():
        raise SystemExit(f"数据库不存在：{db_path}")
    stats = write_payload(db_path, cfg, args.out)
    print(
        f"已导出 {args.out}：{stats['core_bytes']} 字节，{stats['accounts']} 个账号，"
        f"{stats['snapshot_files']} 个作品趋势文件，{stats['follower_files']} 个粉丝趋势文件，"
        f"{stats['video_files']} 个账号作品文件"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

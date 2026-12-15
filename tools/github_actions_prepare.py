#!/usr/bin/env python3
"""GitHub Actions 环境准备：把本地配置切成 CI 可运行形态，并同步账号库。

用法：
    python tools/github_actions_prepare.py --seed seed/accounts.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from panel_metrics import config  # noqa: E402
from panel_metrics.db import Database  # noqa: E402


def load_seed(path: Path) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"读取种子账号失败：{path}：{exc}") from exc
    if not isinstance(data, list):
        raise SystemExit(f"种子账号必须是 JSON 数组：{path}")
    items = []
    seen = set()
    for row in data:
        if not isinstance(row, dict):
            continue
        sec_uid = str(row.get("sec_uid") or "").strip()
        if not sec_uid or sec_uid in seen:
            continue
        seen.add(sec_uid)
        items.append({
            "sec_uid": sec_uid,
            "nickname": str(row.get("nickname") or ""),
            "profile_url": str(row.get("profile_url") or f"https://www.douyin.com/user/{sec_uid}"),
            "enabled": bool(row.get("enabled", True)) and not bool(row.get("deleted", False)),
            "deleted": bool(row.get("deleted", False)),
        })
    return items


def detect_chromium_major() -> str:
    """启动一次 Playwright Chromium，读取实际浏览器大版本。

    GitHub runner 没有本机 Chrome，UA 必须和 Playwright 下载的 Chromium
    版本一致，否则指纹与 UA 对不上。
    """
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            try:
                version = str(browser.version or "")
            finally:
                browser.close()
        match = re.search(r"(\d+)", version)
        return match.group(1) if match else ""
    except Exception:
        return ""


def sync_seed(db: Database, seed_path: Path) -> None:
    """把 seed/accounts.json upsert 进本地库；deleted 条目执行删除。"""
    accounts_before = db.list_accounts()
    by_uid = {account["sec_uid"]: account for account in accounts_before}
    removed = 0
    for item in load_seed(seed_path):
        existing = by_uid.get(item["sec_uid"])
        if item.get("deleted"):
            if existing:
                db.delete_account(int(existing["id"]))
                removed += 1
            continue
        nickname = item["nickname"] or None
        enabled = bool(item.get("enabled", True))
        if (
            existing
            and existing["profile_url"] == item["profile_url"]
            and (not nickname or existing["nickname"] == nickname)
            and bool(existing["enabled"]) == enabled
        ):
            continue
        account = db.upsert_account(item["sec_uid"], item["profile_url"], nickname=nickname)
        if bool(account["enabled"]) != enabled:
            db.set_account_enabled(int(account["id"]), enabled)

    accounts = db.list_accounts()
    if not accounts_before:
        print(f"已从 {seed_path} 初始化 {len(accounts)} 个账号")
    else:
        print(
            f"已同步 {seed_path}：账号 {len(accounts_before)} → {len(accounts)}"
            + (f"，删除 {removed}" if removed else "")
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="准备 GitHub Actions 采集环境")
    parser.add_argument(
        "--seed",
        default=str(APP_DIR / "seed" / "accounts.json"),
        help="每次 CI 运行同步的账号清单 JSON",
    )
    args = parser.parse_args(argv)

    cfg = config.load_config()
    chromium_major = detect_chromium_major()
    user_agent = config.chrome_ua(f"{chromium_major}.0.0.0") if chromium_major else ""
    # GitHub Actions runner 没有本机 Chrome；使用 Playwright 自带 Chromium。
    cfg.update({
        "browser_channel": "",
        "headless": True,
        "collect_mode": "auto",
        "http_fallback_browser": True,
        "http_parallel_workers": 3,
        "http_profile_attempts": 1,
        "user_agent": user_agent,
    })
    config.save_config(cfg)

    cookie = config.read_cookie(cfg)
    if "sessionid=" not in cookie:
        print(
            "错误：data/cookie.txt 缺少 sessionid。请在仓库 Secrets 中配置 "
            "DOUYIN_COOKIE，并在 workflow 中写入 data/cookie.txt。",
            file=sys.stderr,
        )
        return 2

    db = Database(config.db_path(cfg))
    db.init()
    sync_seed(db, Path(args.seed))

    print(f"数据库：{db.path}")
    print(f"采集模式：{cfg.get('collect_mode')}；browser_channel={cfg.get('browser_channel')!r}")
    print(f"浏览器 UA：{cfg.get('user_agent') or '按 config.chrome_ua() 兜底'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

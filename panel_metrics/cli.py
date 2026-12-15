"""命令行入口：serve / login / collect / add / list / xhs-*。"""
from __future__ import annotations

import argparse

from panel_metrics import config
from panel_metrics.collect.errors import CollectorError, InputError
from panel_metrics.collect.inputs import resolve_account_input
from panel_metrics.db import Database


def cmd_add(db: Database, text: str, name: str | None) -> int:
    try:
        sec_uid, profile_url = resolve_account_input(text)
    except InputError as exc:
        print(f"输入错误：{exc}")
        return 2
    account = db.upsert_account(sec_uid, profile_url, nickname=name)
    print(f"已添加：{account['nickname'] or '待采集'}  {account['sec_uid']}")
    print("运行 python app.py collect 立即抓取一次。")
    return 0


def cmd_list(db: Database) -> int:
    accounts = db.list_accounts()
    if not accounts:
        print("还没有账号，先运行 python app.py add <主页链接>")
        return 0
    for account in accounts:
        print(
            f"#{account['id']:>2}  {account['nickname'] or '待采集':<12}  "
            f"{account['sec_uid']}  {account['last_status'] or '未采集'}  "
            f"{account['last_collected_at'] or ''}"
        )
    return 0


def cmd_collect(cfg: dict, db: Database, account_id: int | None) -> int:
    from panel_metrics.collect.errors import CollectorError
    from panel_metrics.jobs.manager import CollectionManager

    manager = CollectionManager(cfg, db)
    try:
        results = manager.collect_once(account_id=account_id)
    except CollectorError as exc:
        print(f"采集未执行：{exc}")
        return 2
    ok = sum(1 for result in results if result.get("ok"))
    print(f"完成：成功 {ok}，失败 {len(results) - ok}")
    for result in results:
        if result.get("ok"):
            print(
                f"  OK  {result.get('nickname') or result.get('sec_uid')}："
                f"{len(result.get('videos') or [])} 条"
            )
        else:
            print(f"  ERR {result.get('sec_uid')}：{result.get('error')}")
    return 0 if ok == len(results) else 1


def cmd_xhs_add(db: Database, text: str, name: str | None = None) -> int:
    from panel_metrics.collect.xhs_profile import resolve_account_input

    try:
        user_id, profile_url = resolve_account_input(text)
    except InputError as exc:
        print(f"输入错误：{exc}")
        return 2
    account = db.upsert_xhs_account({
        "user_id": user_id,
        "profile_url": profile_url,
        "nickname": (name or "").strip(),
    })
    print(f"已添加小红书账号：{account['nickname'] or '待采集'}  {account['user_id']}")
    print("运行 python app.py xhs-collect 立即抓取账号资料与前三条笔记。")
    return 0


def cmd_xhs_list(db: Database) -> int:
    accounts = db.list_xhs_accounts()
    if not accounts:
        print("还没有小红书账号，先运行 python app.py xhs-add <主页链接或用户 ID>")
        return 0
    for account in accounts:
        print(
            f"#{account['id']:>2}  {account['nickname'] or '待采集':<14}  "
            f"{account['user_id']}  粉丝 {account['follower_count']:>6}  "
            f"笔记 {account['note_count']:>4}  {account['last_status'] or '未采集'}  "
            f"{account['last_collected_at'] or ''}"
        )
    return 0


def cmd_xhs_collect(cfg: dict, db: Database, account_id: int | None,
                    limit: int | None, with_detail: bool) -> int:
    from panel_metrics.jobs.xhs_manager import XhsCollectionManager

    manager = XhsCollectionManager(cfg, db)
    try:
        results = manager.collect_once(
            account_id=account_id, trigger="cli", with_detail=with_detail, limit=limit
        )
    except CollectorError as exc:
        print(f"采集未执行：{exc}")
        return 2
    ok = sum(1 for result in results if result.get("ok"))
    print(f"完成：成功 {ok}，失败 {len(results) - ok}")
    for result in results:
        if result.get("ok"):
            print(
                f"  OK  {result.get('nickname') or result.get('user_id')}："
                f"{len(result.get('notes') or [])} 条笔记"
            )
        else:
            print(f"  ERR {result.get('user_id')}：{result.get('error')}")
    return 0 if ok == len(results) else 1


def _find_account(db: Database, text: str) -> dict | None:
    value = (text or "").strip()
    if not value:
        return None
    accounts = db.list_accounts()
    if value.isdigit():
        match = next((item for item in accounts if int(item["id"]) == int(value)), None)
        if match:
            return match
    for item in accounts:
        if value in (item.get("sec_uid"), item.get("nickname"), item.get("profile_url")):
            return item
    lowered = value.lower()
    return next(
        (item for item in accounts
         if lowered in str(item.get("nickname") or "").lower()
         or value in str(item.get("profile_url") or "")),
        None,
    )


def cmd_app_metric_add(db: Database, cfg: dict, text: str, interactive: int | None,
                       fans_index: int | None, captured_at: str | None,
                       source: str | None) -> int:
    from panel_metrics import app_metrics
    from panel_metrics import timeutil

    account = _find_account(db, text)
    if not account:
        print(f"找不到账号：{text}")
        return 2
    if interactive is None and fans_index is None:
        print("至少要提供 --interactive 或 --fans-index")
        return 2
    entry = {
        "captured_at": captured_at or timeutil.now_iso(),
        "interactive_fans_30d": interactive,
        "fans_index": fans_index,
        "source": source or "app_screenshot",
    }
    try:
        saved = app_metrics.add_entry(
            account["sec_uid"], account.get("nickname") or "", entry, cfg,
        )
    except ValueError as exc:
        print(f"录入失败：{exc}")
        return 2
    print(
        f"已录入 {account.get('nickname') or account['sec_uid']}："
        f"30日互动粉丝 {saved['interactive_fans_30d'] if saved['interactive_fans_30d'] is not None else '—'}"
        f" · 粉丝指数 {saved['fans_index'] if saved['fans_index'] is not None else '—'}"
        f" · {saved['captured_at']}"
    )
    return 0


def cmd_app_metric_import(db: Database, cfg: dict, directory: str, account_text: str | None,
                          captured_at: str | None, source: str | None,
                          dry_run: bool) -> int:
    from panel_metrics import app_metrics, app_metric_import, timeutil

    try:
        images = app_metric_import.collect_images(directory)
    except FileNotFoundError as exc:
        print(exc)
        return 2
    if not images:
        print(f"{directory} 里没有截图（支持 png/jpg/webp/bmp/tiff/heic）")
        return 2

    accounts = db.list_accounts()
    forced = _find_account(db, account_text) if account_text else None
    if account_text and not forced:
        print(f"找不到账号：{account_text}")
        return 2

    ok = skipped = 0
    for image in images:
        try:
            fields = app_metric_import.ocr_image(image)
        except Exception as exc:
            print(f"  ERR {image.name}：{exc}")
            skipped += 1
            continue
        account = forced or None
        if account is None and fields.get("nickname"):
            name = fields["nickname"]
            account = next((a for a in accounts if (a.get("nickname") or "") == name), None)
            if account is None:
                hits = [a for a in accounts if name and name in (a.get("nickname") or "")]
                account = hits[0] if len(hits) == 1 else None
        if account is None:
            print(f"  SKIP {image.name}：识别到「{fields.get('nickname') or '?'}」，"
                  f"本地没有同名账号；用 --account 指定")
            skipped += 1
            continue
        if fields.get("interactive_fans_30d") is None:
            print(f"  SKIP {image.name}：没认出「30日互动粉丝」的数值")
            skipped += 1
            continue
        stamp = captured_at or _date_from_screenshot(fields.get("date")) or timeutil.now_iso()
        entry = {
            "captured_at": stamp,
            "interactive_fans_30d": fields.get("interactive_fans_30d"),
            "fans_index": fields.get("fans_index"),
            "source": source or "app_screenshot",
        }
        shown = (f"{account.get('nickname') or account['sec_uid']}：30日互动粉丝 "
                 f"{entry['interactive_fans_30d']} · 粉丝指数 "
                 f"{entry['fans_index'] if entry['fans_index'] is not None else '—'}")
        if dry_run:
            print(f"  DRY {image.name} → {shown} · {stamp}")
            ok += 1
            continue
        app_metrics.add_entry(account["sec_uid"], account.get("nickname") or "", entry, cfg)
        print(f"  OK  {image.name} → {shown} · {stamp}")
        ok += 1
    print(f"完成：{ok} 张，跳过 {skipped} 张{('（试运行，未写入）' if dry_run else '')}")
    return 0 if ok else 1


def _date_from_screenshot(text: str | None) -> str:
    """OCR 里的 MM-DD 只是图表标注，按当前年份补成 ISO 时间。"""
    from datetime import datetime

    if not text:
        return ""
    try:
        month, day = (int(part) for part in str(text).split("-"))
        now = datetime.now().astimezone()
        stamp = now.replace(month=month, day=day, hour=12, minute=0, second=0, microsecond=0)
        if stamp > now:
            stamp = stamp.replace(year=stamp.year - 1)
        return stamp.isoformat(timespec="seconds")
    except (ValueError, TypeError):
        return ""


def cmd_app_metrics(db: Database, cfg: dict) -> int:
    from panel_metrics import app_metrics

    metrics = app_metrics.load(cfg)
    if not metrics:
        print("还没有 App 端指标，运行 python app.py app-metric <账号> --interactive 1234000")
        return 0
    for account in db.list_accounts():
        item = metrics.get(account["sec_uid"])
        if not item:
            continue
        latest = item["entries"][-1]
        print(
            f"#{account['id']:>2} {account.get('nickname') or item.get('nickname') or '-'}  "
            f"30日互动粉丝 {latest.get('interactive_fans_30d')}  "
            f"粉丝指数 {latest.get('fans_index')}  {latest['captured_at']}"
        )
    return 0


def cmd_xhs_notes(db: Database, account_id: int | None, limit: int) -> int:
    notes = db.xhs_notes(account_id=account_id, limit=limit)
    if not notes:
        print("还没有小红书笔记，先运行 python app.py xhs-collect")
        return 0
    for note in notes:
        stats = note.get("latest") or {}
        print(
            f"{note['note_id']}  {note.get('title') or '(无标题)'}\n"
            f"  @{note.get('author_name') or '-'}  {note.get('note_type')}  "
            f"赞 {stats.get('liked_count', 0)} 藏 {stats.get('collected_count', 0)} "
            f"评 {stats.get('comment_count', 0)} 转 {stats.get('share_count', 0)}\n"
            f"  {note.get('share_url') or ''}"
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="抖音账号最新作品监控 + 小红书账号笔记采集")
    parser.add_argument(
        "command", nargs="?", default="serve",
        choices=[
            "serve", "login", "collect", "add", "list",
            "app-metric", "app-metrics", "app-metric-import",
            "xhs-add", "xhs-list", "xhs-collect", "xhs-notes",
        ],
    )
    parser.add_argument("value", nargs="?", help="add/xhs-add 的主页链接或账号 ID")
    parser.add_argument("--name", help="添加账号时指定显示名")
    parser.add_argument("--account-id", type=int, help="只采集指定账号 id")
    parser.add_argument("--limit", type=int, help="小红书每个账号最多采集条数，默认 3")
    parser.add_argument("--no-detail", action="store_true", help="小红书只抓主页卡片，不抓详情")
    parser.add_argument("--interactive", type=int, help="30日互动粉丝数（App 粉丝页）")
    parser.add_argument("--fans-index", type=int, help="粉丝指数（App 粉丝页）")
    parser.add_argument("--at", help="截图对应时间，ISO 格式，默认当前时间")
    parser.add_argument("--source", help="指标来源，默认 app_screenshot")
    parser.add_argument("--account", help="截图目录对应的账号（id/昵称/sec_uid），单账号截图时用")
    parser.add_argument("--dry-run", action="store_true", help="只识别不写入")
    parser.add_argument("--host", help="覆盖监听地址")
    parser.add_argument("--port", type=int, help="覆盖监听端口")
    args = parser.parse_args(argv)

    cfg = config.load_config()
    if args.host:
        cfg["host"] = args.host
    if args.port:
        cfg["port"] = args.port

    if args.command == "login":
        from panel_metrics.collect.browser import interactive_login

        return 0 if interactive_login(cfg) else 1

    db = Database(config.db_path(cfg))
    db.init()

    if args.command == "collect":
        return cmd_collect(cfg, db, args.account_id)
    if args.command == "add":
        if not args.value:
            print("用法：python app.py add <主页链接或 sec_uid> [--name 名称]")
            return 2
        return cmd_add(db, args.value, args.name)
    if args.command == "list":
        return cmd_list(db)
    if args.command == "app-metric":
        if not args.value:
            print("用法：python app.py app-metric <账号 id/昵称/sec_uid> --interactive 1234000 [--fans-index 2789000] [--at 2026-12-12]")
            return 2
        return cmd_app_metric_add(
            db, cfg, args.value, args.interactive, args.fans_index,
            args.at, args.source,
        )
    if args.command == "app-metrics":
        return cmd_app_metrics(db, cfg)
    if args.command == "app-metric-import":
        if not args.value:
            print("用法：python app.py app-metric-import <截图目录> [--account 账号] [--at 时间] [--dry-run]")
            return 2
        return cmd_app_metric_import(
            db, cfg, args.value, args.account, args.at, args.source, args.dry_run,
        )
    if args.command == "xhs-add":
        if not args.value:
            print("用法：python app.py xhs-add <主页链接或 24 位用户 ID>")
            return 2
        return cmd_xhs_add(db, args.value)
    if args.command == "xhs-list":
        return cmd_xhs_list(db)
    if args.command == "xhs-collect":
        return cmd_xhs_collect(
            cfg, db, args.account_id, args.limit, not args.no_detail
        )
    if args.command == "xhs-notes":
        return cmd_xhs_notes(db, args.account_id, max(1, int(args.limit or 50)))

    from panel_metrics.server.app import serve

    serve(cfg)
    return 0

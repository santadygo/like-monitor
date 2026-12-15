"""回填抖音 / 小红书账号的全部历史作品。

常规采集只取每个账号的最新 N 条（top_n / xhs_note_limit），本工具用于一次性
补齐全量作品目录：
- 抖音：按 max_cursor 逐页请求 /aweme/post/，直到 has_more=0；
- 小红书：打开账号主页并监听 user_posted 分页响应，滚动直到 has_more=0。

默认只抓作品卡片，不抓小红书笔记详情；需要完整正文/互动数时加 --detail
（请求量很大，建议单独安排）。
"""
from __future__ import annotations

import argparse
import json
import time
from typing import Iterable

from playwright.sync_api import sync_playwright

from panel_metrics import config
from panel_metrics.collect import browser as douyin_browser
from panel_metrics.collect import direct
from panel_metrics.collect import xhs_parsing, xhs_profile
from panel_metrics.collect.errors import CollectorError, RiskControlError
from panel_metrics.collect.xhs import XhsClient, parse_cookie
from panel_metrics.db import Database


def _accounts(rows: list[dict], account_id: int | None, limit: int | None) -> list[dict]:
    if account_id is not None:
        rows = [row for row in rows if int(row["id"]) == int(account_id)]
    if limit is not None:
        rows = rows[: max(0, int(limit))]
    return rows


# ---------------- 抖音 ----------------

def fetch_douyin_pages(client: direct.HttpClient, session: direct.Session,
                       sec_uid: str, max_pages: int, page_gap: float,
                       log=print) -> list[dict]:
    """按 cursor 拉取一个账号的全部作品，按 aweme_id 去重。"""
    cursor = "0"
    seen: set[str] = set()
    videos: list[dict] = []
    for page in range(1, max_pages + 1):
        params = direct.post_params(session, sec_uid)
        params["max_cursor"] = cursor
        url = f"{direct.DOUYIN_HOST}{direct.POST_API}?{direct.encode_query(params)}"
        url = direct.sign_web_url(url, session.uifid)
        body = direct.request_json(client, session, url, sec_uid)
        items = body.get("aweme_list") or []
        added = 0
        for item in items:
            if not isinstance(item, dict):
                continue
            author = item.get("author") or {}
            author_sec = str(author.get("sec_uid") or "")
            if author_sec and author_sec != sec_uid:
                continue
            aweme_id = str(item.get("aweme_id") or "")
            if not aweme_id or aweme_id in seen:
                continue
            seen.add(aweme_id)
            videos.append(parsing_extract(item))
            added += 1
        next_cursor = str(body.get("max_cursor") or "")
        has_more = bool(body.get("has_more"))
        log(f"    抖音第 {page} 页：本页 {len(items)} 条，新增 {added} 条，累计 {len(seen)}；"
            f"has_more={int(has_more)}")
        if not has_more or not next_cursor or next_cursor == cursor:
            break
        cursor = next_cursor
        if page_gap > 0:
            time.sleep(page_gap)
    return videos


def parsing_extract(item: dict) -> dict:
    from panel_metrics.collect.parsing import extract_aweme
    return extract_aweme(item)


def backfill_douyin(db: Database, cfg: dict, account_id: int | None,
                    max_pages: int, limit: int | None,
                    page_gap: float, log=print) -> int:
    from panel_metrics.collect.browser import VIEWPORT, close_session, open_context, seed_cookies

    accounts = _accounts(db.list_accounts(enabled_only=True), account_id, limit)
    if not accounts:
        raise CollectorError("没有可回填的抖音账号")
    run_id = db.create_run("backfill", len(accounts), platform="douyin")
    ok = failed = total = 0
    log(f"抖音全量回填批次 #{run_id}：{len(accounts)} 个账号")
    with sync_playwright() as p:
        pw_browser, context, persistent = open_context(
            p, cfg, bool(cfg.get("headless", True)), VIEWPORT, log=log
        )
        try:
            if persistent:
                douyin_browser.close_stale_pages(context)
            seed_cookies(context, douyin_browser.parse_cookie(config.read_cookie(cfg)), persistent)
            session = direct.bootstrap_session(context, cfg, log=log)
            client = direct.HttpClient(session.cookie_header)
            try:
                for index, account in enumerate(accounts, start=1):
                    name = account.get("nickname") or account["sec_uid"][-10:]
                    log(f"[{index}/{len(accounts)}] 抖音 {name}")
                    try:
                        videos = fetch_douyin_pages(
                            client, session, account["sec_uid"],
                            max_pages=max_pages, page_gap=page_gap, log=log,
                        )
                        if not videos:
                            raise CollectorError("接口没有返回作品")
                        for video in videos:
                            video_id = db.upsert_video(int(account["id"]), video)
                            db.insert_snapshot(video_id, run_id, video.get("stats") or {})
                        db.update_account_result(int(account["id"]), "ok", "")
                        total += len(videos)
                        ok += 1
                        log(f"    完成 {name}：{len(videos)} 条")
                    except Exception as exc:
                        failed += 1
                        message = f"{type(exc).__name__}: {exc}"
                        db.update_account_result(int(account["id"]), "error", message)
                        log(f"    失败 {name}：{message}")
                    db.update_run_progress(
                        run_id, f"{index}/{len(accounts)} 已完成 {name}，累计 {total} 条"
                    )
            finally:
                client.close()
        finally:
            close_session(pw_browser, context)
    status = "ok" if failed == 0 else ("partial" if ok else "error")
    db.finish_run(run_id, status, ok, failed, f"成功 {ok}，失败 {failed}，作品 {total}")
    log(f"抖音全量回填结束：成功 {ok}，失败 {failed}，作品 {total}")
    return 0 if failed == 0 else 1


# ---------------- 小红书 ----------------

def _xhs_cookies(cookie_raw: str) -> list[dict]:
    pairs, _ = parse_cookie(cookie_raw)
    return [
        {
            "name": name,
            "value": value,
            "domain": ".xiaohongshu.com",
            "path": "/",
            "httpOnly": False,
            "secure": True,
            "sameSite": "Lax",
        }
        for name, value in pairs.items()
    ]


def _parse_xhs_cards(items: Iterable[dict]) -> list[dict]:
    notes: list[dict] = []
    for item in items:
        note = xhs_parsing.note_from_profile_item(item)
        if note:
            notes.append(note)
    return notes


def fetch_xhs_cards(page, profile: dict, max_scrolls: int, log=print) -> list[dict]:
    """监听主页 user_posted 分页响应并滚动，返回全部笔记卡片。"""
    pages: list[tuple[list[dict], bool, str]] = []
    notes: dict[str, dict] = {}

    def handle_response(resp):
        if "/api/sns/web/v1/user_posted" not in resp.url:
            return
        try:
            body = resp.json()
        except Exception:
            return
        data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, dict):
            return
        raw = data.get("notes") or []
        parsed = _parse_xhs_cards(raw)
        pages.append((parsed, bool(data.get("has_more")), str(data.get("cursor") or "")))
        for note in parsed:
            notes[note["note_id"]] = note

    page.on("response", handle_response)
    try:
        page.goto(profile.get("profile_url") or xhs_profile.profile_url(profile["user_id"]),
                  wait_until="domcontentloaded", timeout=60000)
        for _ in range(50):
            if pages:
                break
            page.wait_for_timeout(200)
        page.wait_for_timeout(800)
        idle = 0
        stagnant = 0
        for scroll in range(1, max_scrolls + 1):
            if pages and not pages[-1][1]:
                idle += 1
            else:
                idle = 0
            if idle >= 3:
                break
            before = sum(len(item[0]) for item in pages)
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.mouse.wheel(0, 3200)
            for _ in range(30):
                page.wait_for_timeout(200)
                after = sum(len(item[0]) for item in pages)
                if after > before:
                    break
            after = sum(len(item[0]) for item in pages)
            log(f"    xhs 第 {scroll} 次滚动：累计 {len(notes)} 条，本页新增 {after - before}")
            if after == before:
                idle += 1
                stagnant += 1
            else:
                stagnant = 0
            if stagnant >= 5:
                log("    连续 5 次滚动无新增，结束该账号")
                break
            if pages and not pages[-1][1] and idle >= 2:
                break
    finally:
        page.remove_listener("response", handle_response)
    return list(notes.values())


def backfill_xhs(db: Database, cfg: dict, account_id: int | None,
                 max_scrolls: int, limit: int | None, with_detail: bool,
                 log=print) -> int:
    accounts = _accounts(db.list_xhs_accounts(enabled_only=True), account_id, limit)
    if not accounts:
        raise CollectorError("没有可回填的小红书账号")
    cookie = config.read_xhs_cookie(cfg)
    if not cookie:
        raise CollectorError("缺少小红书 Cookie：请配置 data/xhs_cookie.txt 或 ~/.xhs_cookie")
    run_id = db.create_run("backfill", len(accounts), platform="xhs")
    ok = failed = total = details = 0
    client = XhsClient(cookie, cfg, logger=log)
    log(f"小红书全量回填批次 #{run_id}：{len(accounts)} 个账号，详情={with_detail}")
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True, channel="chrome")
        except Exception:
            browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            viewport={"width": 1280, "height": 900},
            user_agent=config.chrome_ua(),
        )
        context.add_cookies(_xhs_cookies(cookie))
        try:
            for index, account in enumerate(accounts, start=1):
                name = account.get("nickname") or account["user_id"]
                log(f"[{index}/{len(accounts)}] 小红书 {name}")
                page = context.new_page()
                try:
                    profile, first_notes = client.fetch_account_profile(account["user_id"])
                    cards = {
                        note["note_id"]: note
                        for note in (first_notes or [])
                        if note.get("note_id")
                    }
                    captured = fetch_xhs_cards(page, {
                        **profile,
                        "user_id": account["user_id"],
                        "profile_url": account.get("profile_url") or profile.get("profile_url"),
                    }, max_scrolls=max_scrolls, log=log)
                    for note in captured:
                        cards[note["note_id"]] = note
                    all_notes = list(cards.values())
                    if not all_notes:
                        raise CollectorError("主页没有返回任何笔记")
                    if with_detail:
                        for note in all_notes:
                            try:
                                detail = client.fetch_detail(note)
                                if detail:
                                    note.update(xhs_parsing.merge_note(note, detail))
                                    details += 1
                            except RiskControlError:
                                log(f"    详情风控，停止补齐：{note.get('note_id')}")
                                break
                            except Exception as exc:
                                log(f"    详情失败 {note.get('note_id')}：{type(exc).__name__}: {exc}")
                    row = db.upsert_xhs_account({
                        **profile,
                        "user_id": account["user_id"],
                        "profile_url": account.get("profile_url") or profile.get("profile_url"),
                    })
                    account_pk = int(row["id"])
                    db.insert_xhs_account_snapshot(account_pk, run_id, profile)
                    for note in all_notes:
                        note["account_id"] = account_pk
                        note_id = db.upsert_xhs_note(note)
                        # 主页卡片的 interact_info 通常只有点赞数；缺详情时写快照会把
                        # 收藏/评论/分享伪造成 0，并污染趋势。只有详情成功的笔记才写快照。
                        if with_detail and note.get("detail_ok"):
                            db.insert_xhs_note_snapshot(note_id, run_id, note.get("stats") or {})
                    db.update_xhs_account_result(account_pk, "ok", "")
                    total += len(all_notes)
                    ok += 1
                    posted = int(profile.get("posted_count") or 0)
                    log(f"    完成 {name}：写入 {len(all_notes)} 条，主页显示 {posted} 条")
                except Exception as exc:
                    failed += 1
                    message = f"{type(exc).__name__}: {exc}"
                    db.update_xhs_account_result(int(account["id"]), "error", message)
                    log(f"    失败 {name}：{message}")
                finally:
                    page.close()
                db.update_run_progress(
                    run_id, f"{index}/{len(accounts)} 已完成 {name}，累计 {total} 条"
                )
        finally:
            context.close()
            browser.close()
    status = "ok" if failed == 0 else ("partial" if ok else "error")
    db.finish_run(run_id, status, ok, failed, f"成功 {ok}，失败 {failed}，笔记 {total}，详情 {details}")
    log(f"小红书全量回填结束：成功 {ok}，失败 {failed}，笔记 {total}，详情 {details}")
    return 0 if failed == 0 else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="回填抖音 / 小红书账号全部作品")
    parser.add_argument("--platform", choices=["douyin", "xhs", "all"], default="all")
    parser.add_argument("--account-id", type=int)
    parser.add_argument("--limit", type=int, help="最多处理几个账号，按库内顺序")
    parser.add_argument("--max-pages", type=int, default=500, help="抖音单账号最大分页")
    parser.add_argument("--max-scrolls", type=int, default=500, help="小红书单账号最大滚动次数")
    parser.add_argument("--page-gap", type=float, default=0.35, help="抖音翻页间隔秒")
    parser.add_argument("--detail", action="store_true", help="小红书同时抓笔记详情（请求量很大）")
    args = parser.parse_args(argv)
    cfg = config.load_config()
    db = Database(config.db_path(cfg))
    db.init()
    rc = 0
    if args.platform in ("douyin", "all"):
        rc |= backfill_douyin(
            db, cfg, args.account_id, max(1, args.max_pages),
            args.limit, max(0.0, args.page_gap),
        )
    if args.platform in ("xhs", "all"):
        rc |= backfill_xhs(
            db, cfg, args.account_id, max(1, args.max_scrolls),
            args.limit, args.detail,
        )
    return rc


if __name__ == "__main__":
    raise SystemExit(main())

"""Playwright 浏览器采集：登录、搜索与作品拦截。

为什么拦截页面接口而不是直接签名调接口
--------------------------------------
`/aweme/v1/web/aweme/post/` 需要 a_bogus 签名，签名算法随前端更新而变化。
Playwright 打开真实主页，让页面自己的 JS 生成签名，我们只读取响应，
维护成本最低。

采集流程：解析输入 → 打开主页 → 监听 post/profile 响应 → 按作者过滤
→ 按发布时间倒序取前 N 条（宽限期内的已知旧作继续采集）。
"""
from __future__ import annotations

import os
import random
import tempfile
import time
import urllib.parse
from datetime import datetime
from pathlib import Path

from panel_metrics import config, timeutil
from panel_metrics.collect.errors import CollectorError, InputError, RiskControlError
from panel_metrics.collect.parsing import (
    POST_API,
    PROFILE_API,
    SEARCH_API,
    candidates_from_payloads,
    capture_matches,
    header_value,
    parse_profile_payload,
    pick_response,
    risk_from_headers,
    videos_from_capture,
)

BROWSER_ARGS = ["--disable-blink-features=AutomationControlled"]
VIEWPORT = {"width": 1440, "height": 900}
PROFILE_LOCK_NAMES = ("SingletonLock", "SingletonCookie", "SingletonSocket")
DOUYIN_HOST = "https://www.douyin.com"


# ---------------- Cookie ----------------

def parse_cookie(raw: str) -> list[dict]:
    cookies = []
    for part in (raw or "").split(";"):
        part = part.strip()
        if "=" not in part:
            continue
        name, value = part.split("=", 1)
        name, value = name.strip(), value.strip()
        if not name:
            continue
        cookies.append({
            "name": name,
            "value": value,
            "domain": ".douyin.com",
            "path": "/",
            # 导出的 Cookie 没有 expires；给较长保存期，是否有效由服务端判断。
            "expires": int(time.time()) + 30 * 86400,
            "secure": True,
            "sameSite": "Lax",
        })
    return cookies


def cookie_to_header(cookies: list[dict]) -> str:
    return "; ".join(f"{c['name']}={c['value']}" for c in cookies)


def write_cookie_file(context, cfg: dict, log=print) -> bool:
    """把浏览器当前有效的抖音 Cookie 原子回写到 cookie.txt。

    profile 会在采集过程中刷新 ttwid/msToken/sessionid，cookie.txt 需要跟着更新，
    否则临时上下文只能拿到一份过期 Cookie。
    """
    try:
        cookies = context.cookies(DOUYIN_HOST)
    except Exception as exc:
        log(f"Cookie 回写跳过：读取浏览器 Cookie 失败（{type(exc).__name__}: {exc}）")
        return False
    cookies = [
        item for item in cookies
        if item.get("name") and item.get("value")
        and "douyin.com" in (item.get("domain") or "")
    ]
    if not any(item.get("name") == "sessionid" and item.get("value") for item in cookies):
        return False

    path = config.cookie_path(cfg)
    tmp_name = ""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=str(path.parent), prefix=path.name + ".", suffix=".tmp"
        )
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(cookie_to_header(cookies))
        os.replace(tmp_name, path)
        tmp_name = ""
        log(f"Cookie 已回写：{path}（{len(cookies)} 项）")
        return True
    except OSError as exc:
        log(f"Cookie 回写失败：{type(exc).__name__}: {exc}")
        return False
    finally:
        if tmp_name:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


# ---------------- 浏览器上下文 ----------------

def _profile_is_locked(profile_dir: Path) -> bool:
    for name in PROFILE_LOCK_NAMES:
        try:
            if os.path.lexists(profile_dir / name):
                return True
        except OSError:
            continue
    return False


def _launch_kwargs(cfg: dict, headless: bool) -> dict:
    return {"headless": headless, "args": list(BROWSER_ARGS)}


def _context_kwargs(cfg: dict, viewport: dict) -> dict:
    kwargs = {
        "locale": "zh-CN",
        "viewport": viewport,
        "timezone_id": "Asia/Shanghai",
    }
    # headless Chrome 默认带 HeadlessChrome，显式同版本 Chrome UA 不暴露脚本特征。
    ua = (cfg.get("user_agent") or "").strip() or config.chrome_ua()
    if ua:
        kwargs["user_agent"] = ua
    return kwargs


def _launch_browser(pw, cfg: dict, headless: bool):
    kwargs = _launch_kwargs(cfg, headless)
    channel = (cfg.get("browser_channel") or "").strip()
    if channel:
        try:
            return pw.chromium.launch(channel=channel, **kwargs)
        except Exception:
            pass
    return pw.chromium.launch(**kwargs)


def _temp_context(pw, cfg: dict, headless: bool, viewport: dict, log=print):
    log("使用临时浏览器上下文（不保留 profile）")
    browser = _launch_browser(pw, cfg, headless)
    return browser, browser.new_context(**_context_kwargs(cfg, viewport)), False


def open_context(pw, cfg: dict, headless: bool, viewport: dict, log=print):
    """打开浏览器上下文，返回 (browser, context, persistent)。

    默认必须使用持久化 profile：它保留 localStorage（xmst/msToken 等）和登录 Cookie。
    profile 被占用时默认等锁释放；确需临时上下文时显式设置 profile_fallback=true。
    """
    profile_value = (cfg.get("browser_profile") or "").strip()
    if not profile_value:
        return _temp_context(pw, cfg, headless, viewport, log=log)

    fallback = bool(cfg.get("profile_fallback", False))
    profile_dir = config.resolve(profile_value)
    try:
        profile_dir.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        if fallback:
            log(f"浏览器 profile 目录不可用，退回临时上下文：{type(exc).__name__}: {exc}")
            return _temp_context(pw, cfg, headless, viewport, log=log)
        raise CollectorError(
            f"浏览器 profile 目录不可用：{type(exc).__name__}: {exc}", retryable=False
        )

    wait_seconds = max(0.0, float(cfg.get("profile_wait_seconds", 15)))
    deadline = time.time() + wait_seconds
    while _profile_is_locked(profile_dir) and time.time() < deadline:
        log("浏览器 profile 正被占用，等待释放…")
        time.sleep(1)
    if _profile_is_locked(profile_dir):
        if fallback:
            log("浏览器 profile 仍被占用，按配置退回临时上下文")
            return _temp_context(pw, cfg, headless, viewport, log=log)
        raise CollectorError(
            "浏览器 profile 正被另一个进程占用。请关闭占用进程后重试；若上次异常退出且确认"
            "没有进程在使用，可删除 profile 下的 Singleton* 文件。确需临时上下文请设置 "
            "profile_fallback=true。",
            retryable=False,
        )

    channels = []
    channel = (cfg.get("browser_channel") or "").strip()
    if channel:
        channels.append(channel)
    channels.append("")
    last_error = None
    for ch in channels:
        kwargs = _launch_kwargs(cfg, headless)
        kwargs.update(_context_kwargs(cfg, viewport))
        if ch:
            kwargs["channel"] = ch
        try:
            context = pw.chromium.launch_persistent_context(str(profile_dir), **kwargs)
            log(f"浏览器 profile：{profile_dir}")
            return None, context, True
        except Exception as exc:
            last_error = exc

    if fallback:
        log(f"持久化 profile 启动失败，按配置退回临时浏览器：{type(last_error).__name__}: {last_error}")
        return _temp_context(pw, cfg, headless, viewport, log=log)
    raise CollectorError(
        f"持久化浏览器 profile 启动失败：{type(last_error).__name__}: {last_error}。"
        "请关闭占用该 profile 的进程，或设置 profile_fallback=true 使用临时上下文。",
        retryable=False,
    )


def _context_has_session(context) -> bool:
    try:
        cookies = context.cookies(DOUYIN_HOST)
    except Exception:
        return False
    return any(c.get("name") == "sessionid" and c.get("value") for c in cookies)


def seed_cookies(context, cookies: list[dict], persistent: bool, log=print) -> None:
    """持久化 profile 已有登录态时不覆盖；临时上下文每次都注入。"""
    if persistent and _context_has_session(context):
        return
    context.add_cookies(cookies)
    if persistent:
        log("profile 未检测到登录态，已注入 Cookie 种子")


def close_session(browser, context) -> None:
    for target in (context, browser):
        if target is None:
            continue
        try:
            target.close()
        except Exception:
            pass


def close_stale_pages(context) -> None:
    for page in list(getattr(context, "pages", []) or []):
        try:
            page.close()
        except Exception:
            pass


# ---------------- 账号搜索 ----------------

def search_accounts(keyword: str, cfg: dict, cookie_raw: str,
                    limit: int = 10, log=print) -> list[dict]:
    """按昵称搜索抖音账号，返回候选列表（不写数据库）。"""
    from playwright.sync_api import sync_playwright

    keyword = (keyword or "").strip()
    if not keyword:
        raise InputError("请输入抖音账号昵称")
    if len(keyword) > 40:
        raise InputError("昵称太长，请控制在 40 个字符以内")

    cookies = parse_cookie(cookie_raw)
    if not cookies:
        raise CollectorError("未配置抖音 Cookie：请先运行 python app.py login 或写入 data/cookie.txt")

    goto_timeout = int(cfg.get("goto_timeout_seconds", 40)) * 1000
    wait_seconds = max(2.0, float(cfg.get("search_wait_seconds", 8)))
    settle_seconds = max(0.8, float(cfg.get("search_settle_seconds", 1.5)))
    payloads: list[dict] = []
    risk_info: dict = {}
    last_payload_at = None
    last_logid = ""
    page_title = ""

    with sync_playwright() as p:
        browser, context, persistent = open_context(
            p, cfg, bool(cfg.get("headless", True)), VIEWPORT, log=log
        )
        try:
            if persistent:
                close_stale_pages(context)
            seed_cookies(context, cookies, persistent, log=log)
            page = context.new_page()

            def handle_risk(resp):
                nonlocal last_logid
                info = risk_from_headers(getattr(resp, "headers", {}) or {})
                if info:
                    risk_info.update(info)
                logid = header_value(getattr(resp, "headers", {}) or {}, "x-tt-logid")
                if logid:
                    last_logid = logid

            def handle_response(resp):
                nonlocal last_payload_at
                if SEARCH_API not in resp.url:
                    return
                try:
                    body = resp.json()
                except Exception:
                    return
                if not isinstance(body, dict) or body.get("status_code") not in (None, 0):
                    return
                input_keyword = (body.get("input_keyword") or "").strip().lower()
                wanted = keyword.lower()
                if input_keyword and wanted not in input_keyword and input_keyword not in wanted:
                    return
                if isinstance(body.get("user_list"), list):
                    payloads.append(body)
                    last_payload_at = time.time()

            page.on("response", handle_risk)
            page.on("response", handle_response)
            page.goto(
                f"{DOUYIN_HOST}/search/{urllib.parse.quote(keyword, safe='')}?type=user",
                wait_until="domcontentloaded",
                timeout=goto_timeout,
            )
            deadline = time.time() + wait_seconds
            while time.time() < deadline:
                # 抖音可能先后返回两组候选；最后一组到达后短暂静默再合并。
                if payloads and last_payload_at and time.time() - last_payload_at >= settle_seconds:
                    break
                page.wait_for_timeout(250)
            try:
                page_title = page.title()
            except Exception:
                page_title = ""
        finally:
            try:
                write_cookie_file(context, cfg, log=log)
            finally:
                close_session(browser, context)

    if not payloads:
        if risk_info:
            raise RiskControlError(
                risk_info.get("kind") or "unknown",
                risk_info.get("detail") or "",
                risk_info.get("logid") or last_logid,
            )
        if "验证" in page_title:
            raise RiskControlError("verify", page_title, last_logid)
        raise CollectorError("搜索接口未返回候选账号，请确认 Cookie 有效或稍后重试", retryable=True)

    return candidates_from_payloads(payloads, keyword, limit)


# ---------------- 单账号 / 批量采集 ----------------

def failure_result(account: dict, error: str) -> dict:
    return {
        "account_id": account.get("id"),
        "ok": False,
        "sec_uid": account.get("sec_uid") or "",
        "error": error,
        "videos": [],
    }


def collect_one_page(context, account: dict, cfg: dict, logs_dir: Path, log=print) -> dict:
    """采集单个账号；失败时抛 CollectorError / RiskControlError。"""
    sec_uid = account["sec_uid"]
    profile_url = account.get("profile_url") or f"{DOUYIN_HOST}/user/{sec_uid}"
    top_n = int(cfg.get("top_n", 3))
    goto_timeout = int(cfg.get("goto_timeout_seconds", 40)) * 1000
    api_wait = int(cfg.get("api_wait_seconds", 20))
    settle = max(0.0, float(cfg.get("response_settle_seconds", 3)))

    page = context.new_page()
    captured: list[dict] = []
    profile_payload: dict = {}
    risk_info: dict = {}
    last_logid = ""

    def handle_response(resp):
        if PROFILE_API in resp.url:
            try:
                body = resp.json()
            except Exception:
                return
            parsed = parse_profile_payload(body, sec_uid)
            if parsed:
                profile_payload.update(parsed)
            return
        if POST_API not in resp.url:
            return
        try:
            body = resp.json()
        except Exception:
            return
        if not isinstance(body, dict) or body.get("status_code") not in (None, 0):
            return
        items = body.get("aweme_list")
        if not isinstance(items, list) or not items:
            return
        captured.append({
            "url": resp.url,
            "items": items,
            "status_code": body.get("status_code"),
            "status_msg": body.get("status_msg") or "",
        })

    def handle_risk(resp):
        nonlocal last_logid
        headers = getattr(resp, "headers", {}) or {}
        info = risk_from_headers(headers)
        if info:
            risk_info.update(info)
        logid = header_value(headers, "x-tt-logid")
        if logid:
            last_logid = logid

    page.on("response", handle_response)
    page.on("response", handle_risk)
    started = time.time()
    try:
        try:
            page.goto(profile_url, wait_until="domcontentloaded", timeout=goto_timeout)
        except Exception as exc:
            if risk_info:
                raise RiskControlError(
                    risk_info.get("kind") or "unknown",
                    risk_info.get("detail") or "",
                    risk_info.get("logid") or last_logid,
                )
            raise CollectorError(f"打开主页失败：{type(exc).__name__}: {exc}", retryable=True) from exc

        # 主页会触发作品/喜欢/收藏多个 tab 的请求：先等 settle 秒把同页响应收齐，
        # 再按「目标作者条目数」选最优，避免把喜欢 tab 当作品 tab。
        first_capture_at = None
        first_match_at = None
        while time.time() - started < api_wait:
            if captured:
                moment = time.time()
                if first_capture_at is None:
                    first_capture_at = moment
                if any(capture_matches(item, sec_uid) for item in captured):
                    if first_match_at is None:
                        first_match_at = moment
                    if moment - first_match_at >= settle:
                        break
                elif moment - first_capture_at >= settle:
                    break
            page.wait_for_timeout(500)

        if not captured:
            for _ in range(2):
                page.mouse.wheel(0, 900)
                page.wait_for_timeout(2500)
                if any(capture_matches(item, sec_uid) for item in captured):
                    break

        capture = pick_response(captured, sec_uid)
        if not capture:
            title = ""
            try:
                title = page.title()
            except Exception:
                pass
            shot = logs_dir / f"fail_{sec_uid[-12:]}_{datetime.now():%Y%m%d_%H%M%S}.png"
            try:
                page.screenshot(path=str(shot), full_page=False)
            except Exception:
                shot = None
            if risk_info:
                raise RiskControlError(
                    risk_info.get("kind") or "unknown",
                    risk_info.get("detail") or "",
                    risk_info.get("logid") or last_logid,
                )
            if "验证" in title:
                raise RiskControlError("verify", title, last_logid)
            reason = "未捕获目标账号作品接口"
            retryable = True
            if "登录" in title:
                reason = "页面要求登录，Cookie 可能已失效"
                retryable = False
            raise CollectorError(
                f"{reason}（页面标题：{title or '空'}；截图：{shot or '未保存'}）",
                retryable=retryable,
            )

        videos, author = videos_from_capture(
            capture,
            sec_uid,
            top_n=top_n,
            known_ids=set(account.get("_known_video_ids") or []),
            grace_hours=int(cfg.get("video_stats_grace_hours", 24) or 0),
        )
        if not videos:
            if risk_info:
                raise RiskControlError(
                    risk_info.get("kind") or "unknown",
                    risk_info.get("detail") or "",
                    risk_info.get("logid") or last_logid,
                )
            raise CollectorError(
                f"接口未返回目标账号作品（{capture.get('status_msg') or '列表为空'}）",
                retryable=True,
            )

        result = {
            "account_id": account.get("id"),
            "ok": True,
            "sec_uid": sec_uid,
            "nickname": author.get("nickname")
            or profile_payload.get("nickname")
            or account.get("nickname") or "",
            "avatar_url": author.get("avatar_url") or "",
            "signature": author.get("signature") or "",
            "follower_count": profile_payload.get("follower_count"),
            "following_count": profile_payload.get("following_count"),
            "videos": videos,
            "error": "",
        }
        follow_text = ""
        if profile_payload.get("follower_count") is not None:
            follow_text = f"，粉丝 {profile_payload['follower_count']:,}"
        log(
            f"    OK：{len(videos)} 条作品，作者 "
            f"{author.get('nickname') or '未知'}{follow_text}（{len(captured)} 个 post 响应）"
        )
        return result
    finally:
        try:
            page.close()
        except Exception:
            pass


def collect_browser(accounts: list[dict], cfg: dict, cookie_raw: str,
                    on_progress=None, log=print) -> list[dict]:
    """浏览器模式批量采集。"""
    from playwright.sync_api import sync_playwright

    cookies = parse_cookie(cookie_raw)
    if not cookies:
        raise CollectorError("未配置抖音 Cookie：请先运行 python app.py login 或写入 data/cookie.txt")

    headless = bool(cfg.get("headless", True))
    gap = float(cfg.get("account_gap_seconds", 2))
    gap_jitter = max(0.0, float(cfg.get("account_gap_jitter_seconds", 0)))
    retry_times = max(0, int(cfg.get("retry_times", 2)))
    backoff_base = max(0.5, float(cfg.get("retry_backoff_seconds", 2)))
    logs_dir = config.APP_DIR / "data" / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    results = []
    with sync_playwright() as p:
        browser, context, persistent = open_context(p, cfg, headless, VIEWPORT, log=log)
        try:
            if persistent:
                close_stale_pages(context)
            seed_cookies(context, cookies, persistent, log=log)

            for index, account in enumerate(accounts, start=1):
                name = account.get("nickname") or account["sec_uid"][:18]
                if on_progress:
                    on_progress(index, len(accounts), account, "start")
                log(f"[{index}/{len(accounts)}] 采集 {name} …")
                results.append(
                    _collect_with_retry(
                        context, account, cfg, logs_dir,
                        retry_times, backoff_base, log,
                    )
                )
                if on_progress:
                    on_progress(index, len(accounts), account, "done")
                if gap and index < len(accounts):
                    sleep_for = gap + (random.uniform(0, gap_jitter) if gap_jitter else 0)
                    time.sleep(max(0.2, sleep_for))
        finally:
            try:
                write_cookie_file(context, cfg, log=log)
            except Exception as exc:
                log(f"Cookie 回写异常：{type(exc).__name__}: {exc}")
            close_session(browser, context)
    return results


def _collect_with_retry(context, account: dict, cfg: dict, logs_dir: Path,
                        retry_times: int, backoff_base: float, log) -> dict:
    attempts = retry_times + 1
    for attempt in range(1, attempts + 1):
        try:
            result = collect_one_page(context, account, cfg, logs_dir, log=log)
            if attempt > 1:
                log(f"    第 {attempt} 次尝试成功")
            return result
        except RiskControlError as exc:
            log(f"    FAIL（风控，不重试）：{exc}")
            return failure_result(account, str(exc))
        except CollectorError as exc:
            if attempt < attempts and getattr(exc, "retryable", True):
                delay = backoff_base * (4 ** (attempt - 1)) + random.uniform(0, 1)
                log(f"    第 {attempt} 次失败：{exc}；{delay:.1f}s 后重试")
                time.sleep(delay)
                continue
            log(f"    FAIL：{exc}")
            return failure_result(account, str(exc))
        except Exception as exc:
            log(f"    FAIL：{type(exc).__name__}: {exc}")
            return failure_result(account, f"{type(exc).__name__}: {exc}")
    return failure_result(account, "未知错误")


def browser_fallback(context, account: dict, cfg: dict, logs_dir, log=print) -> dict:
    """HTTP 单账号失败时，用同一个浏览器 context 回退到主页采集。"""
    try:
        result = collect_one_page(context, account, cfg, logs_dir, log=log)
        if result.get("ok"):
            log("    浏览器回退成功")
        return result
    except Exception as exc:
        return failure_result(account, f"HTTP 失败且浏览器回退失败：{type(exc).__name__}: {exc}")


# ---------------- 登录 ----------------

def interactive_login(cfg: dict, timeout_seconds: int = 180) -> bool:
    """打开可见浏览器，等待扫码登录，成功后把 Cookie 写入 data/cookie.txt。"""
    from playwright.sync_api import sync_playwright

    cookie_path = config.cookie_path(cfg)
    cookie_path.parent.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser, context, persistent = open_context(
            p, cfg, False, {"width": 1280, "height": 860}, log=print
        )
        try:
            if persistent:
                close_stale_pages(context)
            page = context.new_page()
            page.goto(DOUYIN_HOST + "/", wait_until="domcontentloaded", timeout=45000)
            print(f"浏览器已打开，请在页面里扫码登录抖音（最多等待 {timeout_seconds} 秒）…")
            deadline = time.time() + timeout_seconds
            ok = False
            while time.time() < deadline:
                page.wait_for_timeout(1000)
                cookies = context.cookies(DOUYIN_HOST)
                if any(c.get("name") == "sessionid" and c.get("value") for c in cookies):
                    ok = True
                    break
            if ok:
                write_cookie_file(context, cfg, log=print)
                print(f"登录成功，Cookie 已写入 {cookie_path}；登录态同时保留在浏览器 profile 中")
            else:
                print("等待超时，未检测到登录态；Cookie 未更新")
            return ok
        finally:
            close_session(browser, context)

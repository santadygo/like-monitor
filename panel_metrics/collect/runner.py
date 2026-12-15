"""采集编排：按模式选择 HTTP 直连 / 浏览器，统一重试、并发与回退。"""
from __future__ import annotations

import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from panel_metrics import config
from panel_metrics.collect import browser, direct
from panel_metrics.collect.errors import CollectorError, RiskControlError


def _collect_http(accounts: list[dict], cfg: dict, cookie_raw: str,
                  on_progress=None, log=print) -> list[dict]:
    """HTTP 直连批量采集：启动一次浏览器取会话，账号可并行发接口请求。"""
    from playwright.sync_api import sync_playwright

    cookies = browser.parse_cookie(cookie_raw)
    if not cookies:
        raise CollectorError("未配置抖音 Cookie：请先运行 python app.py login 或写入 data/cookie.txt")

    headless = bool(cfg.get("headless", True))
    gap = max(0.0, float(cfg.get("http_account_gap_seconds", 0.6)))
    gap_jitter = max(0.0, float(cfg.get("http_account_gap_jitter_seconds", 0.5)))
    retry_times = max(0, int(cfg.get("retry_times", 2)))
    backoff_base = max(0.3, float(cfg.get("http_retry_backoff_seconds", 1.0)))
    fallback = bool(cfg.get("http_fallback_browser", True))
    workers = max(1, int(cfg.get("http_parallel_workers", 3)))
    logs_dir = config.APP_DIR / "data" / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    results: list[dict | None] = [None] * len(accounts)
    thread_local = threading.local()
    session: direct.Session

    def get_client() -> direct.HttpClient:
        client = getattr(thread_local, "client", None)
        if client is None:
            client = direct.HttpClient(session.cookie_header)
            thread_local.client = client
        return client

    def collect_http(account: dict) -> tuple[dict, Exception | None]:
        """只走 HTTP；浏览器回退由主线程统一处理。"""
        last_error = None
        attempts = retry_times + 1
        for attempt in range(1, attempts + 1):
            try:
                result = direct.collect_one(get_client(), session, account, cfg, log=log)
                if attempt > 1:
                    log(f"    第 {attempt} 次尝试成功")
                return result, None
            except RiskControlError as exc:
                log(f"    FAIL（HTTP 风控）：{exc}")
                return browser.failure_result(account, str(exc)), exc
            except CollectorError as exc:
                last_error = exc
                if attempt < attempts and getattr(exc, "retryable", True):
                    delay = backoff_base * (3 ** (attempt - 1)) + random.uniform(0, 0.5)
                    log(f"    第 {attempt} 次失败：{exc}；{delay:.1f}s 后重试")
                    time.sleep(delay)
                    continue
                log(f"    FAIL（HTTP）：{exc}")
                return browser.failure_result(account, str(exc)), exc
            except Exception as exc:
                last_error = exc
                log(f"    FAIL（HTTP）：{type(exc).__name__}: {exc}")
                return browser.failure_result(account, f"{type(exc).__name__}: {exc}"), exc
        return browser.failure_result(account, str(last_error or "未知错误")), last_error

    with sync_playwright() as p:
        pw_browser, context, persistent = browser.open_context(
            p, cfg, headless, browser.VIEWPORT, log=log
        )
        try:
            if persistent:
                browser.close_stale_pages(context)
            browser.seed_cookies(context, cookies, persistent, log=log)
            session = direct.bootstrap_session(context, cfg, log=log)

            if workers <= 1:
                for index, account in enumerate(accounts, start=1):
                    name = account.get("nickname") or account["sec_uid"][:18]
                    if on_progress:
                        on_progress(index, len(accounts), account, "start")
                    log(f"[{index}/{len(accounts)}] 采集 {name} …")
                    result, error = collect_http(account)
                    if error and fallback:
                        log("    HTTP 失败，回退浏览器采集")
                        result = browser.browser_fallback(context, account, cfg, logs_dir, log=log)
                    results[index - 1] = result
                    if on_progress:
                        on_progress(index, len(accounts), account, "done")
                    if gap and index < len(accounts):
                        time.sleep(max(0.1, gap + (random.uniform(0, gap_jitter) if gap_jitter else 0)))
            else:
                log(f"HTTP 并行采集：{len(accounts)} 个账号，{workers} 路")
                failed: list[tuple[int, dict, Exception | None]] = []
                with ThreadPoolExecutor(max_workers=workers) as executor:
                    future_map = {}
                    for index, account in enumerate(accounts, start=1):
                        name = account.get("nickname") or account["sec_uid"][:18]
                        if on_progress:
                            on_progress(index, len(accounts), account, "start")
                        log(f"[{index}/{len(accounts)}] 采集 {name} …")
                        future_map[executor.submit(collect_http, account)] = (index, account)

                    for future in as_completed(future_map):
                        index, account = future_map[future]
                        try:
                            result, error = future.result()
                        except Exception as exc:
                            result = browser.failure_result(account, f"{type(exc).__name__}: {exc}")
                            error = exc
                        results[index - 1] = result
                        if error is not None:
                            failed.append((index - 1, account, error))
                        if on_progress:
                            on_progress(index, len(accounts), account, "done")

                if fallback and failed:
                    log(f"HTTP 失败 {len(failed)} 个账号，开始逐个回退浏览器")
                    for index, account, error in failed:
                        log(f"    回退 {account.get('nickname') or account['sec_uid'][:18]}：{error}")
                        results[index] = browser.browser_fallback(
                            context, account, cfg, logs_dir, log=log
                        )
        finally:
            try:
                browser.write_cookie_file(context, cfg, log=log)
            except Exception as exc:
                log(f"Cookie 回写异常：{type(exc).__name__}: {exc}")
            browser.close_session(pw_browser, context)
    return [
        result if result is not None else browser.failure_result(account, "未知错误")
        for result, account in zip(results, accounts)
    ]


def collect_accounts(accounts: list[dict], cfg: dict, cookie_raw: str,
                     on_progress=None, log=print) -> list[dict]:
    """按 collect_mode 选择 HTTP 直连或浏览器模式。"""
    mode = str(cfg.get("collect_mode") or "auto").strip().lower()
    if mode not in ("auto", "http", "browser"):
        log(f"未知 collect_mode={mode!r}，按 auto 处理")
        mode = "auto"

    if mode in ("auto", "http"):
        if direct.available():
            try:
                return _collect_http(accounts, cfg, cookie_raw, on_progress=on_progress, log=log)
            except Exception as exc:
                if mode == "auto":
                    log(f"HTTP 模式不可用，回退浏览器：{type(exc).__name__}: {exc}")
                else:
                    raise
        elif mode == "http":
            raise CollectorError(f"HTTP 模式不可用：{direct.import_error()}", retryable=False)
        else:
            log(f"HTTP 模式不可用，回退浏览器：{direct.import_error()}")

    return browser.collect_browser(accounts, cfg, cookie_raw, on_progress=on_progress, log=log)

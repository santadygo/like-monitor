"""抖音 web 接口直连采集（HTTP 模式）。

把「每个账号打开一次主页」改成「启动时打开一次浏览器取会话，
然后每个账号只发 2 个接口请求」：
  - /aweme/v1/web/aweme/post/       作品列表
  - /aweme/v1/web/user/profile/other/ 粉丝/关注

a_bogus 由 vendored 的 f2 ABogus 生成（Apache-2.0，见 third_party/）。
webSign 的 timestamp + x-secsdk-web-signature 按公开抓包协议独立实现。
"""
from __future__ import annotations

import hashlib
import json
import random
import re
import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any

import requests

from panel_metrics import config
from panel_metrics.collect.errors import CollectorError, RiskControlError
from panel_metrics.collect.parsing import (
    POST_API,
    PROFILE_API,
    first_url,
    header_value,
    parse_legacy_profile,
    parse_profile_payload,
    risk_from_headers,
    videos_from_capture,
)

try:
    from third_party.f2_abogus import ABogus, BrowserFingerprintGenerator
except Exception as exc:  # pragma: no cover - 依赖缺失时由浏览器模式兜底
    ABogus = None
    BrowserFingerprintGenerator = None
    IMPORT_ERROR = f"{type(exc).__name__}: {exc}"
else:
    IMPORT_ERROR = ""

DOUYIN_HOST = "https://www.douyin.com"
TIMEOUT_MS = 15000

# secsdk webSign 的固定盐，来自抖音 web 端抓包协议。
WEBSIGN_CONST = "B17E966B19D1B0818A9CF01E9A527E4E"
WEBSIGN_SAFE = "!*'()"


def available() -> bool:
    return ABogus is not None


def import_error() -> str:
    return IMPORT_ERROR


@dataclass
class Session:
    """直连请求所需的浏览器会话值，由 bootstrap_session 一次性采集。"""

    user_agent: str
    webid: str
    uifid: str
    ms_token: str
    verify_fp: str
    screen_width: str
    screen_height: str
    cpu_core_num: str
    device_memory: str
    downlink: str
    round_trip_time: str
    browser_version: str
    own_sec_uid: str
    signer: Any
    cookie_header: str = ""
    # ABogus 生成器不是线程安全的；并行采集时只锁签名，不锁网络请求。
    signer_lock: Any = field(default_factory=threading.Lock, repr=False, compare=False)


# ---------------- 会话初始化 ----------------

def _safe_json(raw: str) -> dict:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
        return value if isinstance(value, dict) else {}
    except Exception:
        return {}


def _browser_version(ua: str) -> str:
    match = re.search(r"Chrome/(\d+)", ua or "")
    if match:
        return f"{match.group(1)}.0.0.0"
    match = re.search(r"Chrome/(\d+)\.", config.chrome_ua())
    return f"{match.group(1)}.0.0.0" if match else "157.0.0.0"


def _random_ms_token(length: int = 107) -> str:
    alphabet = "ABCDEFGHIGKLMNOPQRSTUVWXYZabcdefghigklmnopqrstuvwxyz0123456789="
    return "".join(random.choice(alphabet) for _ in range(length))


def _metric(value, default: str) -> str:
    if value is None or value == "":
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number <= 0:
        return default
    return str(int(number)) if number.is_integer() else str(number)


def bootstrap_session(context, cfg: dict, log=print) -> Session:
    """打开一次浏览器，读取直连接口需要的 Cookie / localStorage 会话值。"""
    if ABogus is None:
        raise CollectorError(
            f"HTTP 模式依赖不可用（third_party/f2_abogus.py 或 gmssl 缺失）：{IMPORT_ERROR}",
            retryable=False,
        )
    goto_timeout = int(cfg.get("goto_timeout_seconds", 40)) * 1000
    page = context.new_page()
    try:
        page.goto(DOUYIN_HOST + "/", wait_until="domcontentloaded", timeout=goto_timeout)
        try:
            page.wait_for_function(
                "() => !!localStorage.getItem('xmst') && !!localStorage.getItem('SysInfo')",
                timeout=3000,
            )
        except Exception:
            page.wait_for_timeout(800)
        cookies = {
            item["name"]: item["value"]
            for item in context.cookies(DOUYIN_HOST)
            if item.get("name") and item.get("value")
        }
        data = page.evaluate(
            """() => ({
                ua: navigator.userAgent,
                screen_width: screen.width,
                screen_height: screen.height,
                cpu: navigator.hardwareConcurrency,
                memory: navigator.deviceMemory,
                downlink: navigator.connection && navigator.connection.downlink,
                rtt: navigator.connection && navigator.connection.rtt,
                sysinfo: localStorage.getItem("SysInfo"),
                tea: localStorage.getItem("__tea_cache_tokens_6383"),
                xmst: localStorage.getItem("xmst"),
                user_info: localStorage.getItem("user_info"),
            })"""
        )
    except Exception as exc:
        raise CollectorError(
            f"HTTP 模式初始化失败：{type(exc).__name__}: {exc}", retryable=True
        ) from exc
    finally:
        try:
            page.close()
        except Exception:
            pass

    uifid = str(cookies.get("UIFID") or "")
    if not uifid:
        raise CollectorError(
            "HTTP 模式缺少 UIFID Cookie：请先用浏览器模式打开一次抖音主页，或重新登录",
            retryable=False,
        )

    webid = str(_safe_json(data.get("sysinfo") or "").get("webid") or "")
    if not webid:
        tea = _safe_json(data.get("tea") or "")
        webid = str(tea.get("user_unique_id") or tea.get("web_id") or "")
    if not webid:
        raise CollectorError(
            "HTTP 模式无法从 localStorage 读取 webid：请先用浏览器模式打开一次抖音主页",
            retryable=False,
        )

    ua = str(data.get("ua") or config.chrome_ua())
    ms_token = str(data.get("xmst") or "")
    if not ms_token:
        ms_token = _random_ms_token()
        log("HTTP 模式未读取到 xmst，使用随机 msToken 兜底")

    session = Session(
        user_agent=ua,
        webid=webid,
        uifid=uifid,
        ms_token=ms_token,
        verify_fp=str(cookies.get("s_v_web_id") or ""),
        screen_width=_metric(data.get("screen_width"), "1440"),
        screen_height=_metric(data.get("screen_height"), "900"),
        cpu_core_num=_metric(data.get("cpu"), "8"),
        device_memory=_metric(data.get("memory"), "8"),
        downlink=_metric(data.get("downlink"), "10"),
        round_trip_time=_metric(data.get("rtt"), "100"),
        browser_version=_browser_version(ua),
        own_sec_uid=str(_safe_json(data.get("user_info") or "").get("uid") or ""),
        signer=ABogus(
            user_agent=ua,
            fp=BrowserFingerprintGenerator.generate_fingerprint("Chrome"),
        ),
        cookie_header="; ".join(f"{name}={value}" for name, value in cookies.items()),
    )
    log(
        "HTTP 会话就绪："
        f"webid={'有' if session.webid else '无'}，"
        f"UIFID={'有' if session.uifid else '无'}，"
        f"msToken={'有' if session.ms_token else '无'}，"
        f"UA={session.user_agent}"
    )
    return session


# ---------------- 签名 ----------------

def encode_query(params: dict) -> str:
    return urllib.parse.urlencode(
        params, quote_via=urllib.parse.quote, safe="", encoding="utf-8"
    )


def _abogus(session: Session, query: str) -> str:
    try:
        with session.signer_lock:
            return session.signer.generate_abogus(query, "GET")[1]
    except Exception as exc:
        raise CollectorError(
            f"a_bogus 生成失败：{type(exc).__name__}: {exc}", retryable=False
        ) from exc


def _encode_component(value) -> str:
    return urllib.parse.quote(str(value), safe=WEBSIGN_SAFE, encoding="utf-8")


def _canonical_query(query: str) -> str:
    parts = []
    for pair in query.split("&"):
        if not pair:
            continue
        key, _, value = pair.partition("=")
        key = urllib.parse.unquote_plus(key, encoding="utf-8", errors="replace")
        value = urllib.parse.unquote_plus(value, encoding="utf-8", errors="replace")
        parts.append(f"{key}={_encode_component(value)}")
    return "&".join(parts)


def sign_web_url(url: str, uifid: str, ts: int | None = None) -> str:
    """给 /aweme/post/ 这类 secsdk 保护接口追加 timestamp + web 签名。"""
    ts = int(ts or time.time())
    base, _, query = url.partition("?")
    pairs = [
        pair for pair in query.split("&")
        if pair and pair.split("=", 1)[0] not in ("timestamp", "x-secsdk-web-signature")
    ]
    canonical = _canonical_query("&".join(pairs))
    names = [pair.split("=", 1)[0] for pair in canonical.split("&") if pair]
    if "uifid" not in names and uifid:
        uid = _encode_component(uifid)
        canonical = f"{canonical}&uifid={uid}" if canonical else f"uifid={uid}"
    signed_query = f"{canonical}&timestamp={ts}" if canonical else f"timestamp={ts}"
    signed_uifid = uifid
    for pair in signed_query.split("&"):
        if pair.startswith("uifid="):
            signed_uifid = urllib.parse.unquote_plus(
                pair[len("uifid="):], encoding="utf-8", errors="replace"
            )
            break
    plain = f"{signed_uifid}_{ts}_{WEBSIGN_CONST}_{signed_query}"
    signature = hashlib.md5(plain.encode("utf-8")).hexdigest()
    return f"{base}?{signed_query}&x-secsdk-web-signature={signature}"


# ---------------- 请求参数 ----------------

def _device_params(session: Session) -> dict:
    """浏览器指纹参数块；profile/post 两个接口共用，顺序保持与真实页面一致。"""
    return {
        "update_version_code": "170400",
        "pc_client_type": "1",
        "pc_libra_divert": "Windows",
        "support_h265": "1",
        "support_dash": "1",
        "cpu_core_num": session.cpu_core_num,
        "version_code": "170400",
        "version_name": "17.4.0",
        "cookie_enabled": "true",
        "screen_width": session.screen_width,
        "screen_height": session.screen_height,
        "browser_language": "zh-CN",
        "browser_platform": "Win32",
        "browser_name": "Chrome",
        "browser_version": session.browser_version,
        "browser_online": "true",
        "engine_name": "Blink",
        "engine_version": session.browser_version,
        "os_name": "Windows",
        "os_version": "10",
        "device_memory": session.device_memory,
        "platform": "PC",
        "downlink": session.downlink,
        "effective_type": "4g",
        "round_trip_time": session.round_trip_time,
        "webid": session.webid,
        "uifid": session.uifid,
        "msToken": session.ms_token,
    }


def profile_params(session: Session, sec_uid: str) -> dict:
    params = {
        "device_platform": "webapp",
        "aid": "6383",
        "channel": "channel_pc_web",
        "publish_video_strategy_type": "2",
        "source": "channel_pc_web",
        "sec_user_id": sec_uid,
        "personal_center_strategy": "1",
        "profile_other_record_enable": "1",
        "land_to": "1",
        **_device_params(session),
    }
    params["a_bogus"] = _abogus(session, encode_query(params))
    if session.verify_fp:
        params["verifyFp"] = session.verify_fp
        params["fp"] = session.verify_fp
    return params


def post_params(session: Session, sec_uid: str) -> dict:
    params = {
        "device_platform": "webapp",
        "aid": "6383",
        "channel": "channel_pc_web",
        "sec_user_id": sec_uid,
        "max_cursor": "0",
        "locate_query": "false",
        "show_live_replay_strategy": "1",
        "need_time_list": "1",
        "time_list_query": "0",
        "whale_cut_token": "",
        "cut_version": "1",
        "count": "18",
        "publish_video_strategy_type": "2",
        "from_user_page": "0" if session.own_sec_uid and session.own_sec_uid == sec_uid else "1",
        **_device_params(session),
        # post 接口的 version_code 与 profile 不同，保持原值。
        "version_code": "290100",
        "version_name": "29.1.0",
    }
    params["a_bogus"] = _abogus(session, encode_query(params))
    if session.verify_fp:
        params["verifyFp"] = session.verify_fp
        params["fp"] = session.verify_fp
    return params


def _headers(session: Session, sec_uid: str) -> dict:
    major = session.browser_version.split(".")[0]
    return {
        "accept": "application/json, text/plain, */*",
        "accept-language": "zh-CN",
        "referer": f"{DOUYIN_HOST}/user/{sec_uid}",
        "sec-ch-ua": f'"Not-A.Brand";v="99", "Google Chrome";v="{major}", "Chromium";v="{major}"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"Windows"',
        "uifid": session.uifid,
        "user-agent": session.user_agent,
    }


# ---------------- HTTP 客户端 ----------------

class HttpClient:
    """requests 客户端；每个采集线程一个实例，Cookie 由 bootstrap 时读取。"""

    def __init__(self, cookie_header: str):
        self._session = requests.Session()
        self._cookie_header = cookie_header or ""

    def get(self, url: str, headers: dict, timeout_ms: int = TIMEOUT_MS):
        merged = dict(headers)
        if self._cookie_header:
            merged.setdefault("cookie", self._cookie_header)
        return self._session.get(
            url, headers=merged, timeout=max(1.0, float(timeout_ms) / 1000)
        )

    def close(self) -> None:
        self._session.close()


def request_json(client: HttpClient, session: Session, url: str, sec_uid: str) -> dict:
    try:
        response = client.get(url, _headers(session, sec_uid), TIMEOUT_MS)
    except Exception as exc:
        raise CollectorError(
            f"HTTP 请求失败：{type(exc).__name__}: {exc}", retryable=True
        ) from exc

    raw = response.text or ""
    headers = dict(response.headers)
    risk = risk_from_headers(headers)
    logid = header_value(headers, "x-tt-logid")

    if response.status_code >= 400:
        if risk:
            raise RiskControlError(
                risk.get("kind") or "http", risk.get("detail") or raw[:120],
                risk.get("logid") or logid,
            )
        kind = "signature" if response.status_code == 403 else "http"
        raise RiskControlError(kind, raw[:120] or f"HTTP {response.status_code}", logid)

    try:
        body = response.json()
    except Exception as exc:
        preview = raw[:120].replace("\n", " ")
        raise CollectorError(
            f"接口返回非 JSON（HTTP {response.status_code}，body={preview!r}）：{type(exc).__name__}",
            retryable=True,
        ) from exc
    if not isinstance(body, dict):
        raise CollectorError("接口返回不是 JSON 对象", retryable=True)

    if risk:
        raise RiskControlError(risk.get("kind") or "api", risk.get("detail") or "",
                               risk.get("logid") or logid)
    code = body.get("status_code")
    msg = str(body.get("status_msg") or "")
    if code not in (None, 0) or msg.lower() == "blocked":
        raise RiskControlError("api", f"status_code={code} status_msg={msg or '-'}", logid)
    return body


# ---------------- 接口封装 ----------------

def fetch_profile(client: HttpClient, session: Session, sec_uid: str) -> dict:
    url = f"{DOUYIN_HOST}{PROFILE_API}?{encode_query(profile_params(session, sec_uid))}"
    parsed = parse_profile_payload(request_json(client, session, url, sec_uid), sec_uid)
    if not parsed:
        raise CollectorError("profile 接口未返回目标账号信息", retryable=True)
    return parsed


def fetch_profile_legacy(client: HttpClient, session: Session, sec_uid: str) -> dict:
    """粉丝兜底接口：iesdouyin v2 user/info，不需要签名，返回千位取整值。"""
    url = (
        "https://www.iesdouyin.com/web/api/v2/user/info/"
        f"?sec_uid={urllib.parse.quote(sec_uid, safe='')}"
    )
    headers = {
        "accept": "application/json, text/plain, */*",
        "referer": f"{DOUYIN_HOST}/",
        "user-agent": session.user_agent,
    }
    try:
        response = client.get(url, headers, TIMEOUT_MS)
    except Exception as exc:
        raise CollectorError(
            f"legacy user/info 请求失败：{type(exc).__name__}: {exc}", retryable=True
        ) from exc
    if response.status_code >= 400:
        raise CollectorError(f"legacy user/info HTTP {response.status_code}", retryable=True)
    try:
        body = response.json()
    except Exception as exc:
        raise CollectorError(
            f"legacy user/info 非 JSON：{type(exc).__name__}", retryable=True
        ) from exc
    if not isinstance(body, dict) or body.get("status_code") not in (None, 0):
        raise CollectorError(
            f"legacy user/info status_code={body.get('status_code') if isinstance(body, dict) else '-'}",
            retryable=True,
        )
    parsed = parse_legacy_profile(body, sec_uid)
    if not parsed:
        raise CollectorError("legacy user/info 未返回目标账号", retryable=True)
    return parsed


def fetch_posts(client: HttpClient, session: Session, sec_uid: str) -> dict:
    url = f"{DOUYIN_HOST}{POST_API}?{encode_query(post_params(session, sec_uid))}"
    url = sign_web_url(url, session.uifid)
    body = request_json(client, session, url, sec_uid)
    items = body.get("aweme_list")
    if not isinstance(items, list) or not items:
        raise CollectorError("post 接口未返回作品列表", retryable=True)
    return {
        "items": items,
        "status_code": body.get("status_code"),
        "status_msg": body.get("status_msg") or "",
    }


def collect_one(client: HttpClient, session: Session, account: dict,
                cfg: dict, log=print) -> dict:
    """采集单个账号，返回与浏览器模式相同结构的 result。"""
    sec_uid = account["sec_uid"]
    top_n = int(cfg.get("top_n", 3))

    capture = fetch_posts(client, session, sec_uid)
    videos, author = videos_from_capture(
        capture,
        sec_uid,
        top_n=top_n,
        known_ids=set(account.get("_known_video_ids") or []),
        grace_hours=int(cfg.get("video_stats_grace_hours", 24) or 0),
    )
    if not videos:
        raise CollectorError("post 接口返回的作品不属于目标账号", retryable=True)

    profile: dict = {}
    profile_error = None
    attempts = max(1, int(cfg.get("http_profile_attempts", 1)))
    for attempt in range(1, attempts + 1):
        try:
            profile = fetch_profile(client, session, sec_uid)
            break
        except RiskControlError as exc:
            profile_error = exc
            break
        except CollectorError as exc:
            profile_error = exc
            if attempt < attempts:
                log(f"    HTTP 粉丝信息第 {attempt} 次失败：{exc}；0.6s 后重试")
                time.sleep(0.6)
    if not profile:
        try:
            profile = fetch_profile_legacy(client, session, sec_uid)
            log("    HTTP 粉丝信息改用 iesdouyin user/info 兜底（粉丝数为千位取整）")
        except (CollectorError, RiskControlError) as legacy_exc:
            profile_error = legacy_exc
            log(f"    HTTP 粉丝信息最终失败，保留作品数据：{profile_error}")

    nickname = (
        author.get("nickname")
        or profile.get("nickname")
        or account.get("nickname")
        or ""
    )
    result = {
        "account_id": account.get("id"),
        "ok": True,
        "sec_uid": sec_uid,
        "nickname": nickname,
        "avatar_url": author.get("avatar_url") or "",
        "signature": author.get("signature") or "",
        "follower_count": profile.get("follower_count"),
        "following_count": profile.get("following_count"),
        "source": profile.get("source") or "douyin_web",
        "videos": videos,
        "error": "",
    }
    follow_text = ""
    if result["follower_count"] is not None:
        follow_text = f"，粉丝 {result['follower_count']:,}"
    log(f"    OK(HTTP)：{len(videos)} 条作品，作者 {nickname or '未知'}{follow_text}")
    return result

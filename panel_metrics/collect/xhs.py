"""小红书客户端：主页 SSR、Cookie、限流、重试与笔记详情。

账号资料和主页笔记列表直接读主页 HTML 的 __INITIAL_STATE__；笔记详情走
xhshow 签名 HTTP。xhshow 只作为详情依赖，未安装时主页列表仍可采集。
"""
from __future__ import annotations

import json
import random
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

from panel_metrics import config
from panel_metrics.collect import xhs_parsing as parsing
from panel_metrics.collect import xhs_profile, xhs_transport
from panel_metrics.collect.errors import CollectorError, RiskControlError

FEED_URL = "https://edith.xiaohongshu.com/api/sns/web/v1/feed"
DEFAULT_REFERER = "https://www.xiaohongshu.com/"


def parse_cookie(raw: str) -> tuple[dict[str, str], str]:
    """兼容 a=b; c=d、Cookie: 头和 cURL -H 'Cookie: ...' 三种粘贴格式。"""
    text = str(raw or "").strip()
    if not text:
        return {}, ""
    # 用户经常直接粘贴浏览器 Copy as cURL；从中精确取 Cookie 头，避免把
    # URL、-H、UA 残留误当成 cookie key。
    patterns = (
        r"-H\s+'[Cc]ookie:\s*([^']+)'",
        r'-H\s+"[Cc]ookie:\s*([^"]+)"',
        r"--header\s+'[Cc]ookie:\s*([^']+)'",
        r"(?:^|\s)-b\s+'([^']+)'",
    )
    for pattern in patterns:
        match = re.search(pattern, text, re.I)
        if match:
            text = match.group(1)
            break
    else:
        match = re.search(r"^\s*cookie:\s*(.+)$", text, re.I | re.M)
        if match:
            text = match.group(1)
    text = re.sub(r"\\\s*\n", "", text)
    text = re.sub(r"\s+", " ", text.replace("\r", " ").replace("\n", " ")).strip().strip("'\"")
    pairs: dict[str, str] = {}
    for chunk in text.split(";"):
        chunk = chunk.strip()
        if "=" not in chunk:
            continue
        key, value = chunk.split("=", 1)
        key, value = key.strip(), value.strip().strip('"')
        if key and " " not in key:
            pairs[key] = value
    header = "; ".join(f"{key}={value}" for key, value in pairs.items())
    return pairs, header


class XhsRateLimiter:
    """全局串行闸门：主页、详情等所有请求共用同一间隔。"""

    def __init__(self, gap_seconds: float = 0.8, jitter_seconds: float = 0.4):
        self.gap = max(0.0, float(gap_seconds))
        self.jitter = max(0.0, float(jitter_seconds))
        self._lock = threading.Lock()
        self._last = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            delay = self.gap - (now - self._last)
            if self.jitter:
                delay += random.uniform(0, self.jitter)
            if delay > 0:
                time.sleep(delay)
            self._last = time.monotonic()


class XhsClient:
    def __init__(self, cookie: str, cfg: dict | None = None, logger=None):
        self.cfg = cfg or {}
        self.log = logger or (lambda message: None)
        self.cookies, self.cookie_header = parse_cookie(cookie)
        self.appid = self.cookies.get("xsecappid") or "xhs-pc-web"
        self.limiter = XhsRateLimiter(
            self.cfg.get("xhs_request_gap_seconds", 0.8),
            self.cfg.get("xhs_request_gap_jitter_seconds", 0.4),
        )
        self.retry_times = max(0, int(self.cfg.get("xhs_retry_times", 2)))
        self.backoff = max(0.1, float(self.cfg.get("xhs_retry_backoff_seconds", 1.5)))
        self.timeout = max(3.0, float(self.cfg.get("xhs_timeout_seconds", 20)))
        self.detail_workers = max(1, int(self.cfg.get("xhs_detail_concurrency", 1)))
        self.transport = str(self.cfg.get("xhs_transport") or "urllib").strip().lower()
        self.impersonate = str(self.cfg.get("xhs_tls_impersonate") or "chrome").strip()
        self._signer = None
        self._signer_lock = threading.Lock()

    def available(self) -> bool:
        return bool(self.cookie_header)

    def _ensure_signer(self):
        if self._signer is not None:
            return self._signer
        with self._signer_lock:
            if self._signer is not None:
                return self._signer
            try:
                from xhshow import Xhshow
            except ImportError as exc:
                raise CollectorError(
                    "小红书签名库未安装，请先执行：pip install xhshow",
                    retryable=False,
                ) from exc
            try:
                self._signer = Xhshow()
            except Exception as exc:
                raise CollectorError(
                    f"小红书签名器初始化失败：{type(exc).__name__}: {exc}",
                    retryable=False,
                ) from exc
            return self._signer

    def _headers(self, method: str, url: str, payload: dict | None = None,
                 params: dict | None = None, referer: str = DEFAULT_REFERER) -> dict:
        headers = {
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Content-Type": "application/json;charset=UTF-8",
            "Origin": "https://www.xiaohongshu.com",
            "Referer": referer,
            "User-Agent": config.chrome_ua(),
            "Cookie": self.cookie_header,
            "sec-ch-ua": '"Google Chrome";v="143", "Chromium";v="143", "Not A(Brand";v="24"',
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"Windows"',
        }
        signer = self._ensure_signer()
        try:
            if method.upper() == "GET":
                signed = signer.sign_headers_get(
                    uri=url, cookies=self.cookies, xsec_appid=self.appid,
                    params=params or {},
                )
            else:
                signed = signer.sign_headers_post(
                    uri=url, cookies=self.cookies, xsec_appid=self.appid,
                    payload=payload or {},
                )
        except Exception as exc:
            raise CollectorError(
                f"小红书请求签名失败：{type(exc).__name__}: {exc}",
                retryable=False,
            ) from exc
        headers.update({str(key): str(value) for key, value in (signed or {}).items()})
        return headers

    def _request(self, method: str, url: str, payload: dict | None = None,
                 params: dict | None = None, referer: str = DEFAULT_REFERER) -> dict:
        if not self.cookie_header:
            raise CollectorError("缺少小红书 Cookie，请配置 xhs_cookie_file", retryable=False)
        query = urllib.parse.urlencode(params or {})
        target = url + ("?" + query if query else "")
        body = None
        if method.upper() != "GET":
            body = json.dumps(payload or {}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        last_error: Exception | None = None
        for attempt in range(self.retry_times + 1):
            self.limiter.wait()
            status = 0
            raw = b""
            try:
                headers = self._headers(method, url, payload, params, referer)
                request = urllib.request.Request(
                    target, data=body, headers=headers, method=method.upper()
                )
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    status = int(getattr(response, "status", 200))
                    raw = response.read()
            except urllib.error.HTTPError as exc:
                status = int(exc.code)
                try:
                    raw = exc.read()
                except Exception:
                    raw = b""
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_error = CollectorError(f"小红书请求失败：{type(exc).__name__}: {exc}")
                if attempt >= self.retry_times:
                    break
                time.sleep(self.backoff + random.uniform(0, 0.4))
                continue

            data = self._decode(raw)
            if attempt:
                self.log(f"xhs retry attempt={attempt} status={status}")
            risk = parsing.risk_from_payload(status, data)
            if risk:
                detail = f"HTTP {status} code={risk.get('code')} {risk.get('message') or ''}".strip()
                raise RiskControlError(str(risk.get("kind") or "xhs"), detail)
            if status >= 400:
                last_error = CollectorError(f"小红书 HTTP {status}：{str(data)[:300]}")
                if status < 500 or attempt >= self.retry_times:
                    break
                time.sleep(self.backoff + random.uniform(0, 0.4))
                continue
            if not raw:
                last_error = CollectorError("小红书返回空响应")
                if attempt >= self.retry_times:
                    break
                time.sleep(self.backoff + random.uniform(0, 0.4))
                continue
            if not isinstance(data, dict):
                last_error = CollectorError("小红书响应不是 JSON 对象")
                if attempt >= self.retry_times:
                    break
                time.sleep(self.backoff + random.uniform(0, 0.4))
                continue
            if data.get("code") not in (0, None) or data.get("success") is False:
                last_error = CollectorError(
                    f"小红书接口错误：code={data.get('code')} msg={data.get('msg')}"
                )
                if attempt >= self.retry_times:
                    break
                time.sleep(self.backoff + random.uniform(0, 0.4))
                continue
            return data
        raise last_error or CollectorError("小红书请求失败")

    @staticmethod
    def _decode(raw: bytes) -> dict:
        if not raw:
            return {}
        try:
            value = json.loads(raw.decode("utf-8", "ignore"))
        except ValueError:
            return {}
        return value if isinstance(value, dict) else {}

    def _fetch_html(self, url: str, referer: str = DEFAULT_REFERER) -> str:
        """主页 HTML 不需要签名；传输层可切换，仍复用限流与重试。"""
        if not self.cookie_header:
            raise CollectorError("缺少小红书 Cookie，请配置 xhs_cookie_file", retryable=False)
        headers = {
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Referer": referer,
            "User-Agent": config.chrome_ua(),
            "Cookie": self.cookie_header,
        }
        last_error: Exception | None = None
        for attempt in range(self.retry_times + 1):
            self.limiter.wait()
            try:
                response = xhs_transport.fetch(
                    url,
                    headers,
                    timeout=self.timeout,
                    transport=self.transport,
                    impersonate=self.impersonate,
                )
            except CollectorError as exc:
                last_error = exc
                if not getattr(exc, "retryable", True) or attempt >= self.retry_times:
                    break
                time.sleep(self.backoff + random.uniform(0, 0.4))
                continue

            status = response.status
            text = response.text
            final_url = response.final_url
            if "/login" in final_url or "website-login" in final_url:
                raise CollectorError(
                    "小红书 Cookie 已失效：主页被重定向到登录页，请重新登录并更新 "
                    "~/.xhs_cookie 或 data/xhs_cookie.txt",
                    retryable=False,
                )
            if status in (429, 461):
                raise RiskControlError("http", f"HTTP {status} 小红书主页")
            if status >= 400:
                last_error = CollectorError(f"小红书主页 HTTP {status}")
            elif not text.strip():
                last_error = CollectorError("小红书主页返回空响应")
            else:
                return text
            self.log(f"xhs profile retry attempt={attempt} status={status}")
            if attempt < self.retry_times:
                time.sleep(self.backoff + random.uniform(0, 0.4))
        raise last_error or CollectorError("小红书主页请求失败")

    def fetch_account_profile(self, user_id: str) -> tuple[dict, list[dict]]:
        """抓主页 SSR：返回账号资料与主页顺序的笔记卡片（最多第一页）。"""
        target = xhs_profile.profile_url(user_id)
        html = self._fetch_html(target)
        try:
            state = xhs_profile.extract_initial_state(html)
            profile, notes = xhs_profile.parse_profile_state(state, user_id)
        except ValueError as exc:
            raise CollectorError(
                f"小红书主页解析失败：{exc}；请检查 Cookie 是否失效",
                retryable=False,
            ) from exc
        if not str(profile.get("nickname") or "").strip():
            raise CollectorError(
                "小红书主页没有返回账号资料：Cookie 可能已失效，请重新登录后更新 Cookie",
                retryable=False,
            )
        self.log(f"xhs profile user={user_id} nickname={profile.get('nickname')} "
                 f"cards={len(notes)}")
        return profile, notes

    def fetch_account(self, user_id: str, limit: int = 3,
                      with_detail: bool = True) -> dict:
        """抓账号资料 + 主页前 N 条笔记；详情失败保留卡片字段。"""
        limit = max(1, int(limit))
        profile, notes = self.fetch_account_profile(user_id)
        notes = notes[:limit]
        if with_detail and notes:
            self._attach_details(notes)
        return {"profile": profile, "notes": notes}

    def collect_account(self, user_id: str, limit: int = 3,
                        with_detail: bool = True) -> dict:
        return self.fetch_account(user_id, limit=limit, with_detail=with_detail)

    def fetch_detail(self, note: dict) -> dict | None:
        note_id = str(note.get("note_id") or "")
        token = _token_from_share_url(str(note.get("share_url") or ""))
        payload = {
            "source_note_id": note_id,
            "image_scenes": ["jpg", "webp", "avif"],
            "extra": {"need_body_topic": "1"},
            "xsec_token": token,
            "xsec_source": "pc_search",
        }
        referer = f"https://www.xiaohongshu.com/explore/{note_id}"
        if token:
            referer += "?" + urllib.parse.urlencode({
                "xsec_token": token, "xsec_source": "pc_search",
            })
        data = self._request("POST", FEED_URL, payload, referer=referer)
        items = (data.get("data") or {}).get("items") or []
        if not items:
            return None
        return parsing.note_from_feed_item(items[0], base=note)

    def _attach_details(self, notes: list[dict]) -> None:
        """详情并发为 1 时串行，风控后停止继续请求。"""
        if not notes:
            return
        if self.detail_workers <= 1:
            for note in notes:
                try:
                    self._attach_detail(note)
                except RiskControlError as exc:
                    note["detail_ok"] = False
                    self.log(f"xhs detail risk note={note.get('note_id')} {exc}")
                    break
            return
        with ThreadPoolExecutor(max_workers=self.detail_workers) as pool:
            futures = {pool.submit(self._attach_detail, note): note for note in notes}
            for future in as_completed(futures):
                note = futures[future]
                try:
                    future.result()
                except RiskControlError as exc:
                    note["detail_ok"] = False
                    self.log(f"xhs detail risk note={note.get('note_id')} {exc}")
                except Exception as exc:
                    self.log(f"xhs detail failed note={note.get('note_id')} {type(exc).__name__}: {exc}")

    def _attach_detail(self, note: dict) -> None:
        note_id = note.get("note_id")
        try:
            detail = self.fetch_detail(note)
            if detail:
                note.update(parsing.merge_note(note, detail))
            else:
                note["detail_ok"] = False
                self.log(f"xhs detail empty note={note_id}")
        except RiskControlError:
            note["detail_ok"] = False
            raise
        except Exception as exc:
            note["detail_ok"] = False
            self.log(f"xhs detail failed note={note_id} {type(exc).__name__}: {exc}")


def _token_from_share_url(url: str) -> str:
    query = urllib.parse.urlparse(url).query
    if not query:
        return ""
    return (urllib.parse.parse_qs(query).get("xsec_token") or [""])[0]

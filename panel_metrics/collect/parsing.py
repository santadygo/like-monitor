"""抖音接口响应解析：风控识别、账号/作品提取与筛选口径。

浏览器拦截与 HTTP 直连共用同一套解析，保证两种采集模式的数据口径一致。
"""
from __future__ import annotations

import base64
import json
import time
import urllib.parse

POST_API = "/aweme/v1/web/aweme/post/"
PROFILE_API = "/aweme/v1/web/user/profile/other/"
SEARCH_API = "/aweme/v1/web/discover/search/"

VIDEO_METRICS = ("digg_count", "comment_count", "share_count", "collect_count")


# ---------------- 通用小工具 ----------------

def header_value(headers: dict, name: str) -> str:
    """Playwright 响应头大小写不统一，按名字忽略大小写取值。"""
    if not isinstance(headers, dict):
        return ""
    wanted = name.lower()
    for key, value in headers.items():
        if str(key).lower() == wanted:
            return str(value or "")
    return ""


def first_url(obj) -> str:
    if not obj:
        return ""
    if isinstance(obj, str):
        return obj
    if isinstance(obj, dict):
        urls = obj.get("url_list") or []
        if urls:
            return urls[0] or ""
        for key in ("url", "uri"):
            if obj.get(key):
                return str(obj[key])
    if isinstance(obj, list):
        for item in obj:
            url = first_url(item)
            if url:
                return url
    return ""


def int_or_none(value):
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


# ---------------- 风控识别 ----------------

def risk_from_headers(headers: dict) -> dict | None:
    """把抖音风控响应头翻译成结构化信息。"""
    logid = header_value(headers, "x-tt-logid")
    bd = header_value(headers, "x-vc-bdturing-parameters")
    if bd:
        subtype = ""
        padded = bd + "=" * (-len(bd) % 4)
        for decoder in (base64.b64decode, base64.urlsafe_b64decode):
            try:
                info = json.loads(decoder(padded).decode("utf-8", "ignore"))
                subtype = str(info.get("subtype") or "")
                break
            except Exception:
                continue
        return {"kind": "bdturing", "detail": subtype, "logid": logid}

    passport = header_value(headers, "x-tt-verify-passport-decision")
    if passport:
        scene = ""
        try:
            body = json.loads(urllib.parse.unquote(passport))
            scene = str((body.get("event_params") or {}).get("verify_scene") or "")
        except Exception:
            pass
        return {"kind": "passport", "detail": scene, "logid": logid}
    return None


# ---------------- 作品提取 ----------------

def _cover_of(aweme: dict) -> str:
    video = aweme.get("video") or {}
    for key in ("cover", "origin_cover", "dynamic_cover"):
        url = first_url(video.get(key))
        if url:
            return url
    images = aweme.get("images") or []
    return first_url(images[0]) if images else ""


def _author_of(aweme: dict) -> dict:
    author = aweme.get("author") or {}
    return {
        "sec_uid": author.get("sec_uid") or "",
        "uid": str(author.get("uid") or ""),
        "nickname": author.get("nickname") or "",
        "avatar_url": first_url(author.get("avatar_thumb"))
        or first_url(author.get("avatar_medium"))
        or first_url(author.get("avatar_larger")),
        "signature": author.get("signature") or "",
    }


def extract_aweme(aweme: dict) -> dict:
    stats = aweme.get("statistics") or {}
    play = int(stats.get("play_count") or 0)
    video = aweme.get("video") or {}
    return {
        "aweme_id": str(aweme.get("aweme_id") or ""),
        "title": (aweme.get("desc") or "").strip(),
        "cover_url": _cover_of(aweme),
        "share_url": f"https://www.douyin.com/video/{aweme.get('aweme_id')}",
        "create_time": int(aweme.get("create_time") or 0),
        "duration_ms": int(video.get("duration") or 0),
        "is_top": bool(aweme.get("is_top") or aweme.get("is_pinned")),
        "author": _author_of(aweme),
        "stats": {
            "play_count": play,
            # 播放量恒为 0 时是「不可见」而不是真实 0。
            "play_visible": play > 0,
            "digg_count": int(stats.get("digg_count") or 0),
            "comment_count": int(stats.get("comment_count") or 0),
            "share_count": int(stats.get("share_count") or 0),
            "collect_count": int(stats.get("collect_count") or 0),
            "source": "douyin_web",
        },
    }


def parse_profile_payload(payload: dict, sec_uid: str) -> dict:
    """从 /user/profile/other/ 响应中取目标账号的粉丝数（精确口径）。"""
    if not isinstance(payload, dict):
        return {}
    if payload.get("status_code") not in (None, 0):
        return {}
    user = payload.get("user")
    if not isinstance(user, dict) or user.get("sec_uid") != sec_uid:
        return {}
    follower = user.get("follower_count")
    if follower is None:
        follower = user.get("mplatform_followers_count")
    return {
        "follower_count": int_or_none(follower),
        "following_count": int_or_none(user.get("following_count")),
        "nickname": (user.get("nickname") or "").strip(),
        "source": "douyin_web",
        "follower_precision": "exact",
    }


def parse_legacy_profile(body: dict, sec_uid: str) -> dict:
    """解析 iesdouyin v2 user/info 兜底响应；user_info 才是数据主体。

    该接口的 mplatform_followers_count 是千位取整值（rounded），
    只在精确接口失败时使用，且入库时会被分源隔离。
    """
    if not isinstance(body, dict) or body.get("status_code") not in (None, 0):
        return {}
    user = body.get("user_info") or body.get("user") or {}
    if not isinstance(user, dict) or user.get("sec_uid") != sec_uid:
        return {}
    follower = user.get("follower_count")
    if follower is None:
        follower = user.get("mplatform_followers_count")
    return {
        "follower_count": int_or_none(follower),
        "following_count": int_or_none(user.get("following_count")),
        "nickname": user.get("nickname") or "",
        "avatar_url": first_url(user.get("avatar_thumb"))
        or first_url(user.get("avatar_medium")),
        "signature": user.get("signature") or "",
        "source": "iesdouyin_user_info",
        "follower_precision": "rounded",
    }


# ---------------- 捕获筛选 ----------------

def sec_uid_from_url(url: str) -> str:
    try:
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        return (query.get("sec_user_id") or [""])[0]
    except Exception:
        return ""


def capture_matches(capture: dict, target_sec_uid: str) -> bool:
    """判断一条接口响应是否属于目标账号。"""
    items = [item for item in (capture.get("items") or []) if isinstance(item, dict)]
    authors = [(item.get("author") or {}).get("sec_uid") for item in items]
    if any(sec == target_sec_uid for sec in authors):
        return True
    if any(sec for sec in authors):
        return False
    return sec_uid_from_url(capture.get("url") or "") == target_sec_uid


def pick_response(captured: list[dict], target_sec_uid: str) -> dict | None:
    """从同页多个 aweme/post 响应中选择目标作者条目最多的一组。"""
    best, best_score = None, -1
    for item in captured:
        items = item.get("items") or []
        score = sum(
            1 for aweme in items
            if isinstance(aweme, dict)
            and (aweme.get("author") or {}).get("sec_uid") == target_sec_uid
        )
        if sec_uid_from_url(item.get("url") or "") == target_sec_uid:
            score += 0.05
        score += min(len(items), 20) / 1000
        if score > best_score:
            best, best_score = item, score
    return best


def videos_from_capture(capture: dict, target_sec_uid: str, top_n: int = 3,
                        known_ids: set[str] | None = None, grace_hours: int = 0,
                        now: float | None = None) -> tuple[list[dict], dict]:
    """按发布时间倒序取前 N 条；被挤出的已知旧作在宽限期内继续采集。

    置顶作品可能排在响应最前，不能直接取前 N 条，必须先按 create_time 排序。
    """
    items = [item for item in (capture.get("items") or []) if isinstance(item, dict)]
    own = [item for item in items if (item.get("author") or {}).get("sec_uid") == target_sec_uid]
    if not own:
        if any((item.get("author") or {}).get("sec_uid") for item in items):
            return [], {}
        own = items
    videos = [extract_aweme(item) for item in own if item.get("aweme_id")]
    videos.sort(key=lambda video: video["create_time"], reverse=True)
    current = videos[:top_n]
    if known_ids and grace_hours > 0:
        now_ts = now if now is not None else time.time()
        for index, video in enumerate(videos[top_n:], start=top_n):
            if video["aweme_id"] not in known_ids:
                continue
            displacing = videos[index - top_n]
            if now_ts - int(displacing["create_time"]) < grace_hours * 3600:
                current.append(video)
    author = current[0]["author"] if current else {}
    return current, author


# ---------------- 搜索候选 ----------------

def candidate_from_user(user: dict, keyword: str) -> dict | None:
    if not isinstance(user, dict):
        return None
    sec_uid = (user.get("sec_uid") or "").strip()
    nickname = (user.get("nickname") or "").strip()
    if not sec_uid or not nickname:
        return None
    signature = (user.get("signature") or "").strip()
    if len(signature) > 120:
        signature = signature[:119] + "…"
    try:
        follower_count = int(user.get("follower_count") or 0)
    except (TypeError, ValueError):
        follower_count = 0
    unique_id = str(user.get("unique_id") or user.get("short_id") or "")
    return {
        "sec_uid": sec_uid,
        "nickname": nickname,
        "avatar_url": first_url(user.get("avatar_thumb"))
        or first_url(user.get("avatar_medium"))
        or first_url(user.get("avatar_larger")),
        "signature": signature,
        "unique_id": "" if unique_id == "0" else unique_id,
        "follower_count": follower_count,
        "verified": bool(user.get("custom_verify") or user.get("enterprise_verify_reason")),
        "profile_url": f"https://www.douyin.com/user/{sec_uid}",
        "matched_keyword": keyword,
    }


def candidates_from_payloads(payloads: list[dict], keyword: str, limit: int = 10) -> list[dict]:
    candidates, seen = [], set()
    for payload in payloads:
        for wrapper in payload.get("user_list") or []:
            user = wrapper.get("user_info") if isinstance(wrapper, dict) else None
            if not isinstance(user, dict):
                user = wrapper
            candidate = candidate_from_user(user, keyword)
            if not candidate or candidate["sec_uid"] in seen:
                continue
            seen.add(candidate["sec_uid"])
            candidates.append(candidate)
    return candidates[:max(1, min(int(limit), 12))]

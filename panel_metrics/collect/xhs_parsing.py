"""小红书响应解析：主页卡片、笔记详情与互动指标归一化。

主页 SSR 卡片通常没有正文和完整互动数，详情接口再补齐。这里统一输出与
抖音作品相近的结构，采集层和持久化层不再关心原始字段差异。
"""
from __future__ import annotations

import re
import urllib.parse

NOTE_ID_RE = re.compile(r"^[0-9a-fA-F]{24}$")
_COUNT_RE = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*([万亿wWkK]?)")
_UNITS = {
    "万": 10000, "w": 10000, "W": 10000,
    "k": 1000, "K": 1000, "亿": 100000000,
}
_CAMEL_1 = re.compile(r"(.)([A-Z][a-z]+)")
_CAMEL_2 = re.compile(r"([a-z0-9])([A-Z])")


def parse_count(value) -> int:
    """把 1.2万 / 3,082 / 10万+ 这类展示值转成整数。"""
    if value is None or value == "":
        return 0
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value).strip().replace(",", "").replace("+", "")
    match = _COUNT_RE.search(text)
    if not match:
        return 0
    try:
        number = float(match.group(1))
    except ValueError:
        return 0
    unit = match.group(2)
    if unit:
        number *= _UNITS.get(unit, 1)
    return int(number)


def is_note_id(value) -> bool:
    return bool(NOTE_ID_RE.match(str(value or "").strip()))


def _first_text(obj, keys: tuple[str, ...]) -> str:
    if not isinstance(obj, dict):
        return ""
    for key in keys:
        value = obj.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, (int, float)):
            return str(value)
    return ""


def _first_url(obj, keys: tuple[str, ...] = ()) -> str:
    if isinstance(obj, str):
        return obj.strip()
    if not isinstance(obj, dict):
        return ""
    for key in keys or ("url", "url_default", "url_pre", "master_url", "cover"):
        value = obj.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, dict):
            nested = _first_url(value)
            if nested:
                return nested
        if isinstance(value, list):
            for item in value:
                nested = _first_url(item)
                if nested:
                    return nested
    return ""


def extract_author(card: dict) -> dict:
    user = card.get("user") or card.get("author") or {}
    if isinstance(user, str):
        return {"user_id": "", "nickname": user, "avatar_url": ""}
    if not isinstance(user, dict):
        return {"user_id": "", "nickname": "", "avatar_url": ""}
    return {
        "user_id": _first_text(user, ("user_id", "id", "userid")),
        "nickname": _first_text(user, ("nickname", "nick_name", "name")),
        "avatar_url": _first_text(user, ("avatar", "avatar_url", "image")),
    }


def extract_images(card: dict) -> list[str]:
    urls: list[str] = []
    for item in card.get("image_list") or []:
        if not isinstance(item, dict):
            continue
        for key in ("url", "url_default", "url_pre"):
            value = item.get(key)
            if isinstance(value, str) and value:
                urls.append(value)
                break
        for info in item.get("info_list") or []:
            url = _first_url(info, ("url", "url_default", "url_pre"))
            if url:
                urls.append(url)
    cover = card.get("cover")
    if isinstance(cover, dict):
        url = _first_url(cover, ("url_default", "url_pre", "url"))
        if url:
            urls.append(url)
        for info in cover.get("info_list") or []:
            url = _first_url(info, ("url", "url_default", "url_pre"))
            if url:
                urls.append(url)
    return list(dict.fromkeys(url for url in urls if url))


def extract_video_url(card: dict) -> str:
    """兼容 video.media.stream 与 live_photo 的 image_list[].stream。"""
    video = card.get("video") or {}
    media = video.get("media") if isinstance(video, dict) else {}
    stream = (media or {}).get("stream") if isinstance(media, dict) else {}
    sources = [stream]
    for image in card.get("image_list") or []:
        if isinstance(image, dict) and isinstance(image.get("stream"), dict):
            sources.append(image["stream"])
    for source in sources:
        if not isinstance(source, dict):
            continue
        for code in ("EF4", "EF5", "EF6", "EF7", "h264", "h265", "av1"):
            for item in source.get(code) or []:
                if not isinstance(item, dict):
                    continue
                url = item.get("master_url") or _first_url(item, ("url", "backup_urls"))
                if url:
                    return url
    if isinstance(video, dict):
        for key in ("master_url", "url", "play_url"):
            value = video.get(key)
            if isinstance(value, str) and value:
                return value
        play_addr = video.get("play_addr") or {}
        url = _first_url(play_addr, ("url_list", "url"))
        if url:
            return url
    return ""


def extract_tags(card: dict) -> list[str]:
    tags: list[str] = []
    for item in card.get("tag_list") or []:
        if isinstance(item, dict):
            name = _first_text(item, ("name", "tag_name"))
            if name:
                tags.append(name)
        elif isinstance(item, str) and item.strip():
            tags.append(item.strip())
    return list(dict.fromkeys(tags))


def extract_stats(card: dict) -> dict:
    info = card.get("interact_info") or card.get("interact") or {}
    if not isinstance(info, dict):
        info = {}
    return {
        "liked_count": parse_count(info.get("liked_count")),
        "collected_count": parse_count(info.get("collected_count")),
        "comment_count": parse_count(info.get("comment_count")),
        "share_count": parse_count(
            info.get("share_count") if info.get("share_count") is not None
            else info.get("shared_count")
        ),
        "source": "xhs_web",
    }


def normalize_timestamp(value) -> int:
    """小红书详情 time 是毫秒；兼容秒级字段。"""
    try:
        stamp = int(value or 0)
    except (TypeError, ValueError):
        return 0
    if stamp > 10_000_000_000:
        stamp //= 1000
    return max(0, stamp)


def build_share_url(note_id: str, token: str = "") -> str:
    base = f"https://www.xiaohongshu.com/explore/{note_id}"
    if token:
        return base + "?" + urllib.parse.urlencode({
            "xsec_token": token,
            "xsec_source": "pc_search",
        })
    return base


def _base_note(note_id: str, card: dict, token: str = "") -> dict:
    content = str(card.get("desc") or card.get("content") or "").strip()
    title = _first_text(card, ("title", "display_title"))
    if not title and content:
        title = content.splitlines()[0][:80]
    note_type = str(card.get("type") or "").strip().lower()
    video_url = extract_video_url(card)
    if note_type not in ("normal", "video"):
        note_type = "video" if video_url else "normal"
    author = extract_author(card)
    images = extract_images(card)
    return {
        "note_id": note_id,
        "title": title,
        "content": content,
        "author": author,
        "author_id": author["user_id"],
        "author_name": author["nickname"],
        "author_avatar": author["avatar_url"],
        "create_time": normalize_timestamp(
            card.get("time") or card.get("timestamp") or card.get("create_time")
        ),
        "note_type": note_type,
        "cover_url": images[0] if images else "",
        "share_url": build_share_url(note_id, token),
        "image_urls": images,
        "video_url": video_url,
        "tags": extract_tags(card),
        "stats": extract_stats(card),
        "detail_ok": False,
    }


def note_from_search_item(item: dict) -> dict | None:
    if not isinstance(item, dict):
        return None
    card = item.get("note_card") or item.get("note") or {}
    if not isinstance(card, dict):
        return None
    # user_posted 直接返回扁平卡片（note_id/display_title 在最外层），
    # 没有 note_card 包装；把外层当作卡片解析。
    if not card and item.get("note_id"):
        card = item
    note_id = str(item.get("id") or item.get("note_id") or card.get("note_id") or "").strip()
    if not is_note_id(note_id):
        return None
    note = _base_note(note_id, card, str(item.get("xsec_token") or card.get("xsec_token") or ""))
    note["detail_ok"] = False
    return note


def snake_key(value: str) -> str:
    """把主页 SSR 的 camelCase 字段转成接口解析器使用的 snake_case。"""
    text = str(value or "")
    text = _CAMEL_1.sub(r"\1_\2", text)
    return _CAMEL_2.sub(r"\1_\2", text).lower()


def snake_keys(value):
    """递归转换 dict key；列表保持顺序。仅用于主页状态的小对象。"""
    if isinstance(value, dict):
        return {snake_key(key): snake_keys(item) for key, item in value.items()}
    if isinstance(value, list):
        return [snake_keys(item) for item in value]
    return value


def note_from_profile_item(item: dict) -> dict | None:
    """主页初始状态里的笔记卡片：noteCard / displayTitle / xsecToken。

    先递归转成接口字段名，再复用搜索卡片解析，避免两套字段映射。
    """
    return note_from_search_item(snake_keys(item))


def note_from_feed_item(item: dict, base: dict | None = None) -> dict | None:
    if not isinstance(item, dict):
        return None
    card = item.get("note_card") or item
    if not isinstance(card, dict):
        return None
    note_id = str(
        card.get("note_id") or item.get("id") or (base or {}).get("note_id") or ""
    ).strip()
    if not is_note_id(note_id):
        return None
    token = ""
    if base:
        share = str(base.get("share_url") or "")
        if "xsec_token=" in share:
            token = urllib.parse.parse_qs(urllib.parse.urlparse(share).query).get(
                "xsec_token", [""]
            )[0]
    note = _base_note(note_id, card, token)
    note["detail_ok"] = True
    return note


def merge_note(base: dict, detail: dict | None) -> dict:
    """详情失败时保留搜索卡片；详情成功时只覆盖非空字段。"""
    if not detail:
        return dict(base)
    merged = dict(base)
    for key in (
        "title", "content", "author_id", "author_name", "author_avatar",
        "note_type", "cover_url", "share_url", "video_url",
    ):
        if detail.get(key):
            merged[key] = detail[key]
    if detail.get("create_time"):
        merged["create_time"] = detail["create_time"]
    if detail.get("image_urls"):
        merged["image_urls"] = list(dict.fromkeys(
            list(base.get("image_urls") or []) + list(detail["image_urls"])
        ))
    if detail.get("tags"):
        merged["tags"] = list(dict.fromkeys(
            list(base.get("tags") or []) + list(detail["tags"])
        ))
    if detail.get("stats"):
        merged["stats"] = detail["stats"]
    merged["detail_ok"] = bool(detail.get("detail_ok", True))
    return merged


def risk_from_payload(status: int, payload: dict | None) -> dict | None:
    """返回结构化风控信息；调用方不应自动重试这些错误。"""
    payload = payload or {}
    code = payload.get("code")
    if status in (429, 461):
        return {"kind": "http", "status": status, "code": code, "message": payload.get("msg") or ""}
    if code in (300031, -100, -101, -104, 300013):
        return {"kind": "api", "status": status, "code": code, "message": payload.get("msg") or ""}
    if payload.get("success") is False and code not in (0, None):
        return {"kind": "api", "status": status, "code": code, "message": payload.get("msg") or ""}
    return None

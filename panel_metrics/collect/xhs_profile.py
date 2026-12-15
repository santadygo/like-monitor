"""小红书账号主页解析与账号输入识别。

主页 HTML 的 SSR 状态同时包含账号资料和第一页笔记卡片，且不需要签名；
比签名 GET user_posted 稳定。这里只负责把 HTML/状态转成统一结构。
"""
from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request

from panel_metrics import config
from panel_metrics.collect import xhs_parsing as parsing
from panel_metrics.collect.errors import InputError

PROFILE_URL = "https://www.xiaohongshu.com/user/profile/{user_id}"
_USER_ID_RE = re.compile(r"(?<![0-9a-fA-F])([0-9a-fA-F]{24})(?![0-9a-fA-F])")
_PROFILE_PATH_RE = re.compile(r"/user/profile/([0-9a-fA-F]{24})")
_UNDEFINED_RE = re.compile(r"(?<![\w\"'])undefined(?![\w\"'])")


def profile_url(user_id: str) -> str:
    return PROFILE_URL.format(user_id=user_id)


def resolve_account_input(text: str) -> tuple[str, str]:
    """从用户 ID、主页链接或分享文案中解析 (user_id, profile_url)。"""
    raw = str(text or "").strip()
    if not raw:
        raise InputError("小红书账号链接或用户 ID 不能为空")
    decoded = urllib.parse.unquote(raw)
    direct = _USER_ID_RE.fullmatch(decoded)
    if direct:
        user_id = direct.group(1).lower()
        return user_id, profile_url(user_id)
    matched = _PROFILE_PATH_RE.search(decoded)
    if matched:
        user_id = matched.group(1).lower()
        return user_id, profile_url(user_id)
    if "/explore/" in decoded or "/discovery/item/" in decoded:
        raise InputError("这是小红书笔记链接，请粘贴账号主页链接或用户 ID")
    matched = _USER_ID_RE.search(decoded)
    if matched:
        user_id = matched.group(1).lower()
        return user_id, profile_url(user_id)
    if "xhslink.com" in decoded or "xiaohongshu.com" in decoded:
        final_url = _follow_redirect(decoded)
        matched = _PROFILE_PATH_RE.search(final_url)
        if matched:
            user_id = matched.group(1).lower()
            return user_id, profile_url(user_id)
        if "/explore/" in final_url or "/discovery/item/" in final_url:
            raise InputError("这是小红书笔记链接，请粘贴账号主页链接或用户 ID")
        matched = _USER_ID_RE.search(final_url)
        if matched:
            user_id = matched.group(1).lower()
            return user_id, profile_url(user_id)
        raise InputError("分享链接没有指向小红书账号主页，请打开账号主页后复制链接")
    raise InputError("无法识别小红书账号：请粘贴主页链接（/user/profile/<id>）或 24 位用户 ID")


def _follow_redirect(url: str) -> str:
    """短链只取最终地址；不读取正文，避免把整页内容留在内存里。"""
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": config.chrome_ua(),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return str(response.geturl() or url)
    except Exception as exc:
        raise InputError(f"短链解析失败：{type(exc).__name__}: {exc}") from exc


def extract_initial_state(html: str) -> dict:
    """从主页 HTML 提取 __INITIAL_STATE__。

    小红书把 JS 字面量 undefined 直接写进状态（不是严格 JSON），先替换为
    null 再解析；替换只针对未被引号包裹的独立 undefined。
    """
    text = str(html or "")
    marker = text.find("__INITIAL_STATE__")
    if marker < 0:
        raise ValueError("主页没有 __INITIAL_STATE__，Cookie 可能失效或被风控")
    start = text.find("{", marker)
    if start < 0:
        raise ValueError("主页状态格式异常：缺少 JSON 起点")
    end = text.find("</script>", start)
    if end < 0:
        end = text.rfind("}") + 1
    raw = text[start:end].strip()
    if raw.endswith(";"):
        raw = raw[:-1].rstrip()
    raw = _UNDEFINED_RE.sub("null", raw)
    try:
        state = json.loads(raw)
    except ValueError:
        # 页面偶发多包一层或尾部有空格，截到最后一个 } 再试一次。
        last = raw.rfind("}")
        if last < 0:
            raise
        state = json.loads(_UNDEFINED_RE.sub("null", raw[:last + 1]))
    if not isinstance(state, dict):
        raise ValueError("主页状态不是 JSON 对象")
    return state


def parse_profile_state(state: dict, user_id: str) -> tuple[dict, list[dict]]:
    """返回 (账号资料, 笔记卡片列表)，笔记按主页顺序保留。"""
    user = state.get("user") if isinstance(state, dict) else None
    if not isinstance(user, dict):
        raise ValueError("主页状态缺少 user 节点")
    page = user.get("userPageData") or user.get("user_page_data") or {}
    if isinstance(page, dict) and "_rawValue" in page:
        page = page.get("_rawValue") or {}
    page = parsing.snake_keys(page if isinstance(page, dict) else {})
    basic = page.get("basic_info") if isinstance(page.get("basic_info"), dict) else {}
    interactions = page.get("interactions") if isinstance(page.get("interactions"), list) else []

    def interaction(kind: str, name: str = "") -> int:
        for item in interactions:
            if not isinstance(item, dict):
                continue
            if item.get("type") == kind or (name and item.get("name") == name):
                return parsing.parse_count(item.get("count") or item.get("i18n_count"))
        return 0

    follower_count = interaction("fans", "粉丝")
    following_count = interaction("follows", "关注")
    liked_collected = interaction("interaction", "获赞与收藏")
    liked_count = parsing.parse_count(page.get("liked"))
    collected_count = parsing.parse_count(page.get("collected"))
    if not liked_collected:
        liked_collected = liked_count + collected_count

    nickname = str(basic.get("nickname") or "").strip()
    profile = {
        "user_id": str(user_id or "").strip().lower(),
        "red_id": str(basic.get("red_id") or "").strip(),
        "nickname": nickname,
        "avatar_url": str(basic.get("imageb") or basic.get("images") or "").strip(),
        "profile_url": profile_url(str(user_id or "").strip().lower()),
        "description": str(basic.get("desc") or "").strip(),
        "ip_location": str(basic.get("ip_location") or "").strip(),
        "follower_count": follower_count,
        "following_count": following_count,
        "liked_count": liked_count,
        "collected_count": collected_count,
        "liked_collected_count": liked_collected,
        "posted_count": parsing.parse_count(page.get("posted")),
    }
    notes = _profile_notes(user.get("notes"))
    return profile, notes


def _profile_notes(value) -> list[dict]:
    """兼容 SSR 的 [ [卡片...], [], ... ] 与响应式 _rawValue 包一层。"""
    pages = value
    if isinstance(pages, dict):
        pages = pages.get("_rawValue") or pages.get("rawValue") or pages.get("notes") or []
    if not isinstance(pages, list):
        return []
    cards: list[dict] = []
    direct = bool(pages) and all(
        isinstance(item, dict) and ("id" in item or "noteCard" in item or "note_card" in item)
        for item in pages
    )
    if direct:
        cards = pages
    else:
        for page in pages:
            if isinstance(page, list):
                cards.extend(item for item in page if isinstance(item, dict))
            elif isinstance(page, dict):
                raw = page.get("_rawValue") or page.get("rawValue") or page.get("notes")
                if isinstance(raw, list):
                    cards.extend(item for item in raw if isinstance(item, dict))
                elif "id" in page or "noteCard" in page or "note_card" in page:
                    cards.append(page)
    notes: list[dict] = []
    seen: set[str] = set()
    for item in cards:
        note = parsing.note_from_profile_item(item)
        if not note or note["note_id"] in seen:
            continue
        seen.add(note["note_id"])
        notes.append(note)
    return notes

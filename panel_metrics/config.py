"""应用配置、路径与运行环境探测。

配置文件：data/config.json（键名与历史版本保持一致，老配置可直接沿用）。
Cookie 文件：data/cookie.txt（抖音网页版 Cookie，一行 key=value; ...）。
"""
from __future__ import annotations

import json
from pathlib import Path

try:  # Windows 下读取 Chrome 版本；其它平台没有 winreg
    import winreg
except ImportError:  # pragma: no cover - 非 Windows
    winreg = None

APP_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = APP_DIR / "data"
WEB_DIR = APP_DIR / "dist" / "pwa-site"
CONFIG_PATH = DATA_DIR / "config.json"
COOKIE_PATH = DATA_DIR / "cookie.txt"

DEFAULTS = {
    "host": "127.0.0.1",
    "port": 8897,
    "db_path": "data/panel_metrics.db",
    "cookie_file": "data/cookie.txt",
    "browser_profile": "data/browser_profile",
    # App 端专有指标（30日互动粉丝/粉丝指数）的截图录入文件。
    "app_metrics_file": "config/app_metrics.json",
    "top_n": 3,
    # 作品被新作品挤出前 top_n 后，仍参与排行/账号对比统计的宽限小时数。
    "video_stats_grace_hours": 24,
    "interval_minutes": 30,
    "jitter_minutes": 3,
    # 云端采集为主时，本机关掉定时与手动采集，只读同步 state 分支。
    "scheduler_enabled": True,
    "collect_enabled": True,
    "state_sync_on_start": False,
    "headless": True,
    "browser_channel": "chrome",
    "goto_timeout_seconds": 40,
    "api_wait_seconds": 20,
    "search_wait_seconds": 8,
    "search_settle_seconds": 1.5,
    "response_settle_seconds": 3,
    "account_gap_seconds": 2,
    "account_gap_jitter_seconds": 2,
    "retry_times": 2,
    "retry_backoff_seconds": 2,
    "profile_wait_seconds": 15,
    "profile_fallback": False,
    # 采集模式：auto=HTTP 优先、失败回退浏览器；http=只走直连接口；browser=原浏览器模式。
    "collect_mode": "auto",
    "http_account_gap_seconds": 0.25,
    "http_account_gap_jitter_seconds": 0.3,
    "http_retry_backoff_seconds": 1,
    "http_fallback_browser": True,
    # HTTP 账号级并发数；1 为串行，3 是当前生产的保守值。
    "http_parallel_workers": 3,
    # 粉丝接口偶发 200 空 body；默认只试 1 次以保住速度，设为 2/3 可提高粉丝完整率。
    "http_profile_attempts": 1,
    # 留空表示使用本机 Chrome 真实 UA。
    "user_agent": "",
    # GitHub Actions：只保存非敏感字段，令牌从环境变量或 data/github_pat 读取。
    "github_repo": "santadygo/panel-metrics",
    "github_workflow": "collect.yml",
    "github_ref": "main",
    "github_pat_file": "data/github_pat",
    # 异常主动告警：Webhook 地址只保存在本地配置，不通过 API 返回。
    "alert_enabled": False,
    "alert_webhook": "",
    "alert_min_severity": "warning",
    "alert_cooldown_minutes": 180,
    "alert_format": "auto",
    # 小红书：Cookie 优先读 xhs_cookie_file，缺失时回退 ~/.xhs_cookie。
    "xhs_cookie_file": "data/xhs_cookie.txt",
    "xhs_note_limit": 3,
    # 主页 HTML 传输：urllib 保持原行为；curl_cffi 使用 Chrome TLS 指纹。
    "xhs_transport": "urllib",
    "xhs_tls_impersonate": "chrome",
    "xhs_request_gap_seconds": 0.8,
    "xhs_request_gap_jitter_seconds": 0.4,
    "xhs_retry_times": 2,
    "xhs_retry_backoff_seconds": 1.5,
    "xhs_timeout_seconds": 20,
    "xhs_detail_concurrency": 1,
    "xhs_log_path": "data/logs/xhs_collect.log",
}


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def resolve(value: str | Path) -> Path:
    path = Path(value)
    return path if path.is_absolute() else (APP_DIR / path)


def load_config() -> dict:
    """读取 data/config.json，缺失的键用默认值补齐。"""
    ensure_dirs()
    cfg = dict(DEFAULTS)
    if CONFIG_PATH.exists():
        try:
            raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        if isinstance(raw, dict):
            cfg.update(raw)
    else:
        save_config(cfg)
    return cfg


def save_config(cfg: dict) -> None:
    ensure_dirs()
    CONFIG_PATH.write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def db_path(cfg: dict) -> Path:
    path = resolve(cfg.get("db_path") or "data/panel_metrics.db")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def cookie_path(cfg: dict) -> Path:
    return resolve(cfg.get("cookie_file") or str(COOKIE_PATH))


def read_cookie(cfg: dict) -> str:
    path = cookie_path(cfg)
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8", errors="ignore").strip()


def cookie_summary(cfg: dict) -> dict:
    """Cookie 只暴露摘要（数量与关键字段是否存在），不回传内容。"""
    raw = read_cookie(cfg)
    pairs = [item for item in raw.split(";") if "=" in item]
    keys = {item.split("=", 1)[0].strip() for item in pairs}
    updated_at = None
    try:
        path = cookie_path(cfg)
        if path.exists():
            updated_at = path.stat().st_mtime
    except OSError:
        updated_at = None
    return {
        "configured": bool(pairs),
        "fields": len(pairs),
        "has_session": "sessionid" in keys,
        "has_csrf": "passport_csrf_token" in keys,
        "updated_at": updated_at,
    }


def xhs_cookie_path(cfg: dict) -> Path:
    """小红书 Cookie 路径；配置路径不存在时回退用户主目录的 .xhs_cookie。"""
    configured = resolve(cfg.get("xhs_cookie_file") or "data/xhs_cookie.txt")
    if configured.exists():
        return configured
    fallback = Path.home() / ".xhs_cookie"
    return fallback if fallback.exists() else configured


def read_xhs_cookie(cfg: dict) -> str:
    path = xhs_cookie_path(cfg)
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8", errors="ignore").strip()


def xhs_cookie_summary(cfg: dict) -> dict:
    """小红书 Cookie 摘要，只返回数量与关键字段是否存在。"""
    raw = read_xhs_cookie(cfg)
    pairs = [item for item in raw.split(";") if "=" in item]
    keys = {item.split("=", 1)[0].strip() for item in pairs}
    configured = resolve(cfg.get("xhs_cookie_file") or "data/xhs_cookie.txt")
    fallback = Path.home() / ".xhs_cookie"
    source = "configured" if configured.exists() else ("home" if fallback.exists() else "missing")
    updated_at = None
    try:
        path = xhs_cookie_path(cfg)
        if path.exists():
            updated_at = path.stat().st_mtime
    except OSError:
        updated_at = None
    return {
        "configured": bool(pairs),
        "fields": len(pairs),
        "has_web_session": "web_session" in keys,
        "has_a1": "a1" in keys,
        "source": source,
        "updated_at": updated_at,
    }


def detect_chrome_version() -> str:
    """读取本机 Chrome 的安装版本；读不到返回空串。

    Chrome 的 UA 必须与浏览器真实版本一致，否则 TLS/JS 指纹与 UA 对不上。
    """
    if winreg is None:
        return ""
    candidates = (
        (winreg.HKEY_CURRENT_USER, r"Software\Google\Chrome\BLBeacon", "version"),
        (
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\Google Chrome",
            "DisplayVersion",
        ),
        (
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Google Chrome",
            "DisplayVersion",
        ),
    )
    for root, key_path, value_name in candidates:
        try:
            with winreg.OpenKey(root, key_path) as key:
                value, _ = winreg.QueryValueEx(key, value_name)
            value = str(value or "").strip()
            if value:
                return value
        except OSError:
            continue
    return ""


def chrome_ua(version: str | None = None) -> str:
    """按真实 Chrome 版本生成 UA；headless 场景同样使用，避免暴露 HeadlessChrome。"""
    raw = (version or detect_chrome_version() or "143.0.0.0").strip()
    major = raw.split(".")[0] or "143"
    return (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        f"Chrome/{major}.0.0.0 Safari/537.36"
    )

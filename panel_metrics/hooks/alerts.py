"""异常主动告警：Webhook / 飞书群机器人。

安全边界：
- Webhook 地址只从配置文件读取，不通过 API 返回；
- 发送内容只包含脱敏后的异常摘要；
- 失败信息不包含 URL 或响应体，避免把密钥写进日志。
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta

from panel_metrics import timeutil
from panel_metrics.db import Database

SEVERITY_ORDER = {"critical": 0, "warning": 1, "info": 2}
SEVERITY_LABEL = {"critical": "严重", "warning": "警告", "info": "提示"}


def _config(cfg: dict) -> tuple[bool, str, str, int, str]:
    enabled = bool(cfg.get("alert_enabled", False))
    webhook = str(cfg.get("alert_webhook") or "").strip()
    minimum = str(cfg.get("alert_min_severity") or "warning").lower()
    if minimum not in SEVERITY_ORDER:
        minimum = "warning"
    cooldown = max(5, int(cfg.get("alert_cooldown_minutes", 180)))
    return enabled, webhook, minimum, cooldown, str(cfg.get("alert_format") or "auto").lower()


def public_status(cfg: dict) -> dict:
    enabled, webhook, minimum, cooldown, fmt = _config(cfg)
    return {
        "enabled": enabled,
        "configured": bool(webhook),
        "min_severity": minimum,
        "cooldown_minutes": cooldown,
        "format": fmt,
        "message": (
            "告警已启用，Webhook 已配置" if enabled and webhook
            else "告警已启用，但未配置 Webhook" if enabled
            else "告警未启用"
        ),
    }


def _pick_format(webhook: str, configured: str) -> str:
    if configured in ("feishu", "generic"):
        return configured
    host = (urllib.parse.urlparse(webhook).hostname or "").lower()
    return "feishu" if ("feishu" in host or "larksuite" in host) else "generic"


def _format_text(anomalies: list[dict], run: dict | None = None) -> str:
    lines = ["[panel-metrics] 发现需要关注的异常"]
    if run:
        lines.append(f"批次：{run.get('id') or '-'} · {run.get('status') or '-'}")
    for item in anomalies:
        level = SEVERITY_LABEL.get(item.get("severity"), item.get("severity") or "提示")
        lines.append(f"[{level}] {item.get('title') or '数据异常'}：{item.get('detail') or ''}")
    return "\n".join(lines)[:4000]


def _payload(text: str, alert_format: str) -> dict:
    if alert_format == "feishu":
        return {"msg_type": "text", "content": {"text": text}}
    return {"text": text, "source": "panel-metrics"}


def _post(webhook: str, payload: dict) -> tuple[bool, str]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        webhook,
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": "panel-metrics"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as response:
            if not (200 <= int(response.status) < 300):
                return False, f"Webhook 返回 HTTP {response.status}"
            raw = response.read(256 * 1024)
            try:
                data = json.loads(raw.decode("utf-8")) if raw else {}
            except (UnicodeDecodeError, ValueError):
                data = {}
            if isinstance(data, dict):
                code = data.get("code", data.get("StatusCode", 0))
                if code not in (0, None, "0"):
                    return False, "Webhook 返回业务错误"
            return True, ""
    except urllib.error.HTTPError as exc:
        return False, f"Webhook 请求失败 HTTP {exc.code}"
    except urllib.error.URLError:
        return False, "Webhook 网络不可达"
    except OSError:
        return False, "Webhook 请求失败"


def send_test(cfg: dict) -> dict:
    enabled, webhook, _, _, fmt = _config(cfg)
    if not enabled:
        return {"ok": False, "message": "告警未启用"}
    if not webhook:
        return {"ok": False, "message": "未配置 Webhook"}
    ok, error = _post(webhook, _payload("[panel-metrics] 测试消息：告警链路正常。", _pick_format(webhook, fmt)))
    return {"ok": ok, "message": "测试消息已发送" if ok else error}


def notify(db: Database, cfg: dict, anomalies: list[dict], run: dict | None = None) -> dict:
    """发送一批异常；相同异常在冷却时间内不重复发送。"""
    enabled, webhook, minimum, cooldown, fmt = _config(cfg)
    if not enabled:
        return {"ok": True, "sent": 0, "skipped": len(anomalies), "message": "告警未启用"}
    if not webhook:
        return {"ok": False, "sent": 0, "skipped": len(anomalies), "message": "未配置 Webhook"}

    min_order = SEVERITY_ORDER[minimum]
    selected = [
        item for item in anomalies
        if SEVERITY_ORDER.get(item.get("severity"), 9) <= min_order
    ]
    if not selected:
        return {"ok": True, "sent": 0, "skipped": len(anomalies), "message": "没有达到阈值的异常"}

    now = timeutil.now()
    cutoff = (now - timedelta(minutes=cooldown)).isoformat(timespec="seconds")
    keys = [str(item.get("id") or item.get("type") or "anomaly") for item in selected]
    recent = db.recent_alert_keys(cutoff, keys)
    fresh = [
        item for item in selected
        if str(item.get("id") or item.get("type") or "anomaly") not in recent
    ]
    if not fresh:
        return {"ok": True, "sent": 0, "skipped": len(selected), "message": "均在冷却时间内"}

    channel = _pick_format(webhook, fmt)
    ok, error = _post(webhook, _payload(_format_text(fresh, run), channel))
    if not ok:
        return {"ok": False, "sent": 0, "skipped": len(anomalies), "message": error}
    db.record_alerts(fresh, channel)
    return {
        "ok": True,
        "sent": len(fresh),
        "skipped": len(anomalies) - len(fresh),
        "message": f"已发送 {len(fresh)} 条异常",
    }

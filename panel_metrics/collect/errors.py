"""采集错误类型：网络、输入与风控三类。"""
from __future__ import annotations


class CollectorError(RuntimeError):
    """采集失败（网络 / Cookie / 页面异常）。"""

    retryable = True

    def __init__(self, message: str = "", retryable: bool = True):
        super().__init__(message)
        self.retryable = retryable


class InputError(ValueError):
    """用户输入的账号标识无法解析。"""


class RiskControlError(CollectorError):
    """抖音风控拦截：人机验证 / 二次验证 / acrawler 挑战页。

    这类错误重试只会加重风控，必须停下来换 Cookie 或降频。
    """

    retryable = False

    def __init__(self, kind: str, detail: str = "", logid: str = ""):
        self.kind = kind or "unknown"
        self.detail = detail or ""
        self.logid = logid or ""
        parts = [f"风控拦截[{self.kind}]"]
        if self.detail:
            parts.append(self.detail)
        if self.logid:
            parts.append(f"logid={self.logid}")
        super().__init__(" ".join(parts), retryable=False)

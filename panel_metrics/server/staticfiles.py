"""Vue 前端构建产物的静态资源服务。"""
from __future__ import annotations

import re
from pathlib import Path

from panel_metrics import config

STATIC_DIR: Path = config.WEB_DIR
STATIC_FILES = {
    "/": "index.html",
    "/index.html": "index.html",
    "/runtime-config.js": "runtime-config.js",
    "/static-api.js": "static-api.js",
    "/manifest.webmanifest": "manifest.webmanifest",
    "/sw.js": "sw.js",
    "/icon-192.png": "icon-192.png",
    "/icon-512.png": "icon-512.png",
    "/icon.svg": "icon.svg",
}
ASSET_PATH = re.compile(r"^/assets/[A-Za-z0-9._-]+$")
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".webmanifest": "application/manifest+json; charset=utf-8",
}


def static_filename(path: str) -> str | None:
    if path in STATIC_FILES:
        return STATIC_FILES[path]
    if ASSET_PATH.fullmatch(path) and Path(path).suffix in {".js", ".css"}:
        return path.lstrip("/")
    return None


def read_static(filename: str) -> tuple[bytes, str] | None:
    root = STATIC_DIR.resolve()
    path = (root / filename).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        return None
    return path.read_bytes(), CONTENT_TYPES.get(path.suffix, "application/octet-stream")

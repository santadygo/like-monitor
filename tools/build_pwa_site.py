#!/usr/bin/env python3
"""构建 Vue 前端并组装公开只读 PWA 站点。"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
OUT = ROOT / "dist" / "pwa-site"
RUNTIME_CONFIG = "window.PANEL_MODE = 'static';\nwindow.PANEL_DATA_URL = './data/mobile.json';\n"
TOKEN_PATTERN = re.compile(r"gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,}")
REQUIRED = (
    "index.html", "runtime-config.js", "static-api.js", "sw.js",
    "manifest.webmanifest", "icon-192.png", "icon-512.png",
)


def _find_node() -> tuple[str | None, Path | None]:
    node = shutil.which("node")
    npm_cli = None
    if node:
        candidate = Path(node).resolve().parent / "node_modules" / "npm" / "bin" / "npm-cli.js"
        if candidate.is_file():
            npm_cli = candidate
    if node and npm_cli:
        return node, npm_cli
    runtime = Path(os.environ.get("LOCALAPPDATA", "")) / "DoubaoWork" / "User Data" / "sandbox_runtime" / "bases"
    candidates = sorted(
        runtime.glob("*/node/node.exe"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for candidate in candidates:
        cli = candidate.parent / "node_modules" / "npm" / "bin" / "npm-cli.js"
        if cli.is_file():
            return str(candidate), cli
    return node, npm_cli


def build_frontend() -> None:
    node, npm_cli = _find_node()
    if not node or not npm_cli or not npm_cli.is_file():
        raise SystemExit("未找到 Node.js 20.19+ 与 npm，请先安装 Node.js 22 LTS")
    env = os.environ.copy()
    env["PATH"] = str(Path(node).resolve().parent) + os.pathsep + env.get("PATH", "")
    if not (FRONTEND / "node_modules").is_dir():
        subprocess.run([node, str(npm_cli), "ci"], cwd=FRONTEND, env=env, check=True)
    subprocess.run([node, str(npm_cli), "run", "build"], cwd=FRONTEND, env=env, check=True)


def copy_data() -> None:
    source = ROOT / "data"
    target = OUT / "data"
    if target.exists():
        shutil.rmtree(target)
    mobile = source / "mobile.json"
    if not mobile.is_file():
        print("警告：没有 data/mobile.json，本次只发布应用壳")
        return
    target.mkdir(parents=True)
    shutil.copy2(mobile, target / "mobile.json")
    for dirname in ("mobile-followers", "mobile-snapshots", "mobile-videos"):
        src = source / dirname
        if src.is_dir():
            shutil.copytree(src, target / dirname)
            print(f"data/{dirname} {len(list(src.glob('*.json')))} files")


def verify_public_site() -> None:
    missing = [name for name in REQUIRED if not (OUT / name).is_file()]
    if missing:
        raise SystemExit(f"前端产物不完整：{', '.join(missing)}")
    for path in OUT.rglob("*"):
        if path.is_file() and path.suffix in {".js", ".json", ".html"}:
            if TOKEN_PATTERN.search(path.read_text(encoding="utf-8", errors="ignore")):
                raise SystemExit(f"公开站点发现疑似令牌：{path.relative_to(OUT)}")
    manifest = json.loads((OUT / "manifest.webmanifest").read_text(encoding="utf-8"))
    if not manifest.get("start_url", "").startswith("./"):
        raise SystemExit("manifest start_url 必须使用相对路径")


def main() -> None:
    parser = argparse.ArgumentParser(description="组装 panel-metrics 公开只读 PWA")
    parser.add_argument("--skip-build", action="store_true", help="前端已由 CI 构建")
    args = parser.parse_args()
    if not args.skip_build:
        build_frontend()
    (OUT / "runtime-config.js").write_text(RUNTIME_CONFIG, encoding="utf-8")
    copy_data()
    verify_public_site()
    print(f"generated {OUT}")


if __name__ == "__main__":
    main()

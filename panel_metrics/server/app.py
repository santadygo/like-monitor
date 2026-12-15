"""标准库 HTTP 服务、路由分派与统一错误边界。"""
from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from panel_metrics import config
from panel_metrics.collect.errors import InputError
from panel_metrics.db import Database
from panel_metrics.hooks import state_sync
from panel_metrics.jobs.manager import CollectionManager
from panel_metrics.jobs.scheduler import start_scheduler
from panel_metrics.jobs.xhs_manager import XhsCollectionManager
from panel_metrics.server import staticfiles
from panel_metrics.server.context import Context
from panel_metrics.server.responses import Response, error_response, read_json
from panel_metrics.server.routes import match

LIVE_RUNTIME_CONFIG = (
    b"window.PANEL_MODE = 'live';\nwindow.PANEL_DATA_URL = './data/mobile.json';\n"
)


def create_handler(manager: CollectionManager, db: Database, cfg: dict):
    ctx = Context(manager, db, cfg, XhsCollectionManager(cfg, db))

    class Handler(BaseHTTPRequestHandler):
        server_version = "PanelMetrics/3.0"

        def log_message(self, fmt, *args):
            if "/api/" in (args[0] if args else ""):
                print(f"{self.address_string()} {fmt % args}", flush=True)

        def _send(self, response: Response):
            self.send_response(response.status)
            self.send_header("Content-Type", response.content_type)
            self.send_header("Content-Length", str(len(response.body)))
            self.send_header("Cache-Control", "no-store")
            for key, value in response.headers.items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(response.body)

        def _dispatch(self, method: str, path: str, query: dict, payload: dict | None = None):
            matched = match(method, path)
            if matched is None:
                return error_response("接口不存在", 404)
            handler, params = matched
            return handler(ctx, params, query, payload or {})

        def do_GET(self):
            parsed = urlparse(self.path)
            path, query = parsed.path, parse_qs(parsed.query)
            try:
                if path == "/runtime-config.js":
                    self._send(Response(200, LIVE_RUNTIME_CONFIG, "application/javascript; charset=utf-8"))
                    return
                filename = staticfiles.static_filename(path)
                if filename is not None:
                    resource = staticfiles.read_static(filename)
                    if resource is None:
                        self._send(error_response("文件不存在", 404))
                    else:
                        body, content_type = resource
                        self._send(Response(200, body, content_type))
                    return
                self._send(self._dispatch("GET", path, query))
            except Exception as exc:
                self._send(error_response(f"{type(exc).__name__}: {exc}", 500))

        def do_POST(self):
            self._write_body("POST")

        def do_PATCH(self):
            self._write_body("PATCH")

        def do_DELETE(self):
            parsed = urlparse(self.path)
            try:
                self._send(self._dispatch("DELETE", parsed.path, parse_qs(parsed.query)))
            except Exception as exc:
                self._send(error_response(f"{type(exc).__name__}: {exc}", 500))

        def _write_body(self, method: str):
            parsed = urlparse(self.path)
            try:
                body = read_json(self)
                self._send(self._dispatch(method, parsed.path, parse_qs(parsed.query), body))
            except (InputError, ValueError) as exc:
                self._send(error_response(str(exc), 400))
            except Exception as exc:
                self._send(error_response(f"{type(exc).__name__}: {exc}", 500))

    return Handler


def serve(cfg: dict) -> None:
    db = Database(config.db_path(cfg))
    db.init()
    if bool(cfg.get("state_sync_on_start", False)):
        try:
            result = state_sync.sync_from_state(db.path, force=True)
            print(f"[state-sync] {result.get('message') or '已检查云端状态库'}", flush=True)
        except Exception as exc:
            print(f"[state-sync] 启动同步跳过：{type(exc).__name__}: {exc}", flush=True)
    manager = CollectionManager(cfg, db)
    stop_event = threading.Event()
    if bool(cfg.get("state_sync_on_start", False)) and not bool(cfg.get("collect_enabled", True)):
        state_sync.start_periodic_sync(db.path, cfg, stop_event)
    if bool(cfg.get("scheduler_enabled", True)):
        start_scheduler(manager, stop_event)
    else:
        print("[scheduler] 本机定时采集已关闭，按云端单写模式运行", flush=True)
    server = ThreadingHTTPServer(
        (cfg.get("host", "127.0.0.1"), int(cfg.get("port", 8897))),
        create_handler(manager, db, cfg),
    )
    server.daemon_threads = True
    print(f"panel-metrics 已启动：http://{cfg.get('host')}:{cfg.get('port')}", flush=True)
    print(f"数据库：{db.path}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("正在停止…", flush=True)
    finally:
        stop_event.set()
        server.server_close()

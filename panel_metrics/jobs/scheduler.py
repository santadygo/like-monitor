"""后台定时调度。"""
from __future__ import annotations

import threading
from datetime import datetime

from panel_metrics import timeutil
from panel_metrics.jobs.manager import CollectionManager


def start_scheduler(manager: CollectionManager, stop_event: threading.Event) -> threading.Thread:
    def loop():
        while not stop_event.is_set():
            try:
                now = timeutil.now()
                target = datetime.fromisoformat(manager.next_run_at)
                if now >= target:
                    started, message = manager.start(trigger="schedule")
                    if started:
                        print(f"[scheduler] {message}", flush=True)
                    else:
                        manager.schedule_next()
            except Exception as exc:
                print(f"[scheduler] {type(exc).__name__}: {exc}", flush=True)
            stop_event.wait(3)

    thread = threading.Thread(target=loop, daemon=True)
    thread.start()
    return thread

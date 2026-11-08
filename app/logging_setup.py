"""앱 로그 — 메모리 버퍼·파일·실시간 스트림."""

from __future__ import annotations

import logging
import queue
import threading
from collections import deque
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
LOG_DIR = ROOT_DIR / "app" / "data" / "logs"
LOG_FILE = LOG_DIR / "worship-admin.log"

_buffer: deque[dict[str, Any]] = deque(maxlen=3000)
_buffer_lock = threading.Lock()
_subscriber_queues: list[queue.Queue[dict[str, Any]]] = []
_subscribers_lock = threading.Lock()

_configured = False


class RingBufferHandler(logging.Handler):
    """최근 로그를 메모리에 보관하고 실시간 구독자에게 전달."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            entry = {
                "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
                "level": record.levelname,
                "logger": record.name,
                "message": self.format(record),
            }
            with _buffer_lock:
                _buffer.append(entry)
            with _subscribers_lock:
                dead: list[queue.Queue[dict[str, Any]]] = []
                for sub in _subscriber_queues:
                    try:
                        sub.put_nowait(entry)
                    except queue.Full:
                        dead.append(sub)
                for sub in dead:
                    _subscriber_queues.remove(sub)
        except Exception:
            self.handleError(record)


def get_recent_logs(limit: int = 200) -> list[dict[str, Any]]:
    with _buffer_lock:
        items = list(_buffer)
    if limit <= 0:
        return items
    return items[-limit:]


def subscribe_log_queue(maxsize: int = 500) -> queue.Queue[dict[str, Any]]:
    q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=maxsize)
    with _subscribers_lock:
        _subscriber_queues.append(q)
    return q


def unsubscribe_log_queue(q: queue.Queue[dict[str, Any]]) -> None:
    with _subscribers_lock:
        if q in _subscriber_queues:
            _subscriber_queues.remove(q)


def setup_logging() -> None:
    global _configured
    if _configured:
        return
    _configured = True

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    ring = RingBufferHandler()
    ring.setFormatter(fmt)

    file_handler = RotatingFileHandler(
        LOG_FILE,
        maxBytes=2_000_000,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(fmt)

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()
    root.addHandler(ring)
    root.addHandler(file_handler)

    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        lg = logging.getLogger(name)
        lg.handlers.clear()
        lg.propagate = True

    logging.getLogger(__name__).info("로깅 초기화 완료 — %s", LOG_FILE)

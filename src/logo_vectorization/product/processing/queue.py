"""Direct-connection PostgreSQL LISTEN/NOTIFY listener with 5s polling fallback (PROC-02)."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

import psycopg

from ..platform.observability import get_product_logger, log_structured

DEFAULT_POLL_INTERVAL_SECONDS = 5.0


class DirectJobNotifier:
    """Maintains a direct autocommit PostgreSQL connection listening for job notifications."""

    def __init__(
        self,
        direct_db_url: str,
        *,
        on_cancel_notify: Callable[[str], None] | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self._db_url = direct_db_url
        self._on_cancel_notify = on_cancel_notify
        self._logger = logger or get_product_logger()
        self._work_event = threading.Event()
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._conn: psycopg.Connection[Any] | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._listen_loop,
            name="processing-listen-notify",
            daemon=True,
        )
        self._thread.start()

    def set_cancel_callback(self, callback: Callable[[str], None] | None) -> None:
        with self._lock:
            self._on_cancel_notify = callback

    def notify_work(self) -> None:
        self._work_event.set()

    def wait_for_work(self, timeout: float = DEFAULT_POLL_INTERVAL_SECONDS) -> bool:
        """Block until notified of new work or until `timeout` expires."""
        if self._stop_event.is_set():
            return False
        signaled = self._work_event.wait(timeout=max(0.01, timeout))
        self._work_event.clear()
        return signaled

    def close(self) -> None:
        self._stop_event.set()
        self._work_event.set()
        with self._lock:
            conn = self._conn
            self._conn = None
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def _listen_loop(self) -> None:
        while not self._stop_event.is_set():
            conn: psycopg.Connection[Any] | None = None
            try:
                conn = psycopg.connect(self._db_url, autocommit=True, connect_timeout=5)
                with self._lock:
                    self._conn = conn
                conn.execute("LISTEN jobs_ready")
                conn.execute("LISTEN jobs_cancel")
                while not self._stop_event.is_set():
                    for notify in conn.notifies(timeout=1.0, stop_after=16):
                        if self._stop_event.is_set():
                            break
                        if notify.channel == "jobs_ready":
                            self._work_event.set()
                        elif notify.channel == "jobs_cancel":
                            with self._lock:
                                cb = self._on_cancel_notify
                            if cb is not None:
                                cb(notify.payload)
            except Exception as exc:
                if not self._stop_event.is_set():
                    log_structured(
                        self._logger,
                        logging.WARNING,
                        "processing.listen_reconnect",
                        error_type=type(exc).__name__,
                    )
                    self._stop_event.wait(timeout=1.0)
            finally:
                with self._lock:
                    if self._conn is conn:
                        self._conn = None
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:
                        pass

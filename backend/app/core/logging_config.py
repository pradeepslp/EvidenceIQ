"""Structured JSON logging and lightweight pilot metrics counters."""

from datetime import datetime, timezone
import json
import logging
import threading
import time
from typing import Any, Dict


class JsonLogFormatter(logging.Formatter):
    """Emits single-line JSON logs without exposing sensitive payloads."""

    def format(self, record: logging.LogRecord) -> str:
        payload: Dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key in ("request_id", "method", "path", "status_code", "latency_ms"):
            val = getattr(record, key, None)
            if val is not None:
                payload[key] = val
        if record.exc_info:
            payload["exc_type"] = record.exc_info[0].__name__ if record.exc_info[0] else "Exception"
        return json.dumps(payload)


def configure_structured_logging(level_name: str = "INFO") -> None:
    root = logging.getLogger()
    root.setLevel(getattr(logging, level_name.upper(), logging.INFO))
    if not any(isinstance(getattr(h, "formatter", None), JsonLogFormatter) for h in root.handlers):
        handler = logging.StreamHandler()
        handler.setFormatter(JsonLogFormatter())
        root.handlers = [handler]


class PilotMetrics:
    """Thread-safe single-process counters for controlled pilot monitoring.

    NOTE: Replace with Prometheus / OpenTelemetry exporter before scaling
    beyond a single backend worker process.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._started_at = time.time()
        self._requests_total = 0
        self._errors_5xx = 0
        self._auth_failures = 0

    def record_request(self, status_code: int) -> None:
        with self._lock:
            self._requests_total += 1
            if status_code >= 500:
                self._errors_5xx += 1
            if status_code in (401, 403):
                self._auth_failures += 1

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "uptime_seconds": int(time.time() - self._started_at),
                "requests_total": self._requests_total,
                "errors_5xx": self._errors_5xx,
                "auth_denials_401_403": self._auth_failures,
            }


metrics = PilotMetrics()

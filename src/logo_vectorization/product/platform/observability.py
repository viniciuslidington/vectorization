"""Structured JSON logging with HMAC pseudonymized user IDs and zero PII."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

PRODUCT_LOGGER_NAME = "logo_vectorization.product"

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
_FORBIDDEN_KEYS = frozenset(
    {
        "email",
        "email_at_link",
        "filename",
        "file_name",
        "token",
        "access_token",
        "refresh_token",
        "id_token",
        "csrf_token",
        "x-csrf-token",
        "password",
        "new_password",
        "current_password",
        "password_hash",
        "secret",
        "cookie",
        "cookies",
        "set-cookie",
        "authorization",
        "code_verifier",
        "code",
        "nonce",
        "invite_code",
        "query",
    }
)


def pseudonymize_user_id(user_id: UUID | str, hmac_key: bytes) -> str:
    """Return a non-reversible HMAC pseudonym for logging user_id (LCH-05)."""
    digest = hmac.new(
        hmac_key, str(user_id).encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return f"u_{digest[:24]}"


def scrub_text(value: str) -> str:
    """Redact emails and Bearer tokens from free-form log strings."""
    cleaned = _EMAIL_RE.sub("[redacted-email]", value)
    cleaned = _BEARER_RE.sub("Bearer [redacted]", cleaned)
    return cleaned


def sanitize_log_fields(fields: Mapping[str, Any]) -> dict[str, Any]:
    """Strip forbidden PII/secret keys and scrub nested strings."""
    sanitized: dict[str, Any] = {}
    for key, val in fields.items():
        lowered = key.lower()
        if lowered in _FORBIDDEN_KEYS:
            continue
        if isinstance(val, Mapping):
            sanitized[key] = sanitize_log_fields(val)
        elif isinstance(val, str):
            sanitized[key] = scrub_text(val)
        elif isinstance(val, UUID):
            sanitized[key] = str(val)
        else:
            sanitized[key] = val
    return sanitized


class JsonLogFormatter(logging.Formatter):
    """Formats log records as single-line JSON with strict PII scrubbing."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": scrub_text(record.getMessage()),
        }
        structured = getattr(record, "structured_fields", None)
        if isinstance(structured, Mapping):
            payload.update(sanitize_log_fields(structured))
        if record.exc_info and record.exc_info[0] is not None:
            payload["exception_type"] = record.exc_info[0].__name__
            if record.exc_info[1] is not None:
                payload["exception_message"] = scrub_text(str(record.exc_info[1]))
        return json.dumps(payload, separators=(",", ":"), default=str)


def get_product_logger() -> logging.Logger:
    """Return the product structured logger, ensuring JSON formatting if unconfigured."""
    logger = logging.getLogger(PRODUCT_LOGGER_NAME)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonLogFormatter())
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    else:
        for existing_handler in logger.handlers:
            if not isinstance(existing_handler.formatter, JsonLogFormatter):
                existing_handler.setFormatter(JsonLogFormatter())
    return logger


def log_structured(
    logger: logging.Logger,
    level: int,
    event: str,
    **fields: Any,
) -> None:
    """Emit a structured JSON log event with PII fields stripped."""
    clean = sanitize_log_fields({"event": event, **fields})
    logger.log(level, event, extra={"structured_fields": clean})


_HISTOGRAM_BUCKETS: tuple[float, ...] = (
    0.01,
    0.05,
    0.1,
    0.25,
    0.5,
    1.0,
    2.5,
    5.0,
    10.0,
    30.0,
    60.0,
    120.0,
)
_ALLOWED_KINDS = frozenset({"process", "inspect", "export"})
_ALLOWED_STAGES = frozenset({"isolating", "extracting", "tracing", "evaluating"})
_ALLOWED_STRATEGIES = frozenset(
    {"native_extraction", "raster_tracing", "hybrid", "unknown"}
)
_ALLOWED_REGION_STATUSES = frozenset(
    {"approved", "needs_review", "failed", "not_processed"}
)
_ALLOWED_EXPORT_FORMATS = frozenset({"svg", "png", "pdf"})
_ALLOWED_EXPORT_DPIS = frozenset({"none", "150", "300", "600"})
_ALLOWED_CACHE_STATES = frozenset({"hit", "miss"})


class _HistogramData:
    """Thread-safe bucketed histogram state."""

    __slots__ = ("buckets", "counts", "total", "count")

    def __init__(self, buckets: tuple[float, ...] = _HISTOGRAM_BUCKETS) -> None:
        self.buckets = buckets
        self.counts = [0 for _ in buckets]
        self.total = 0.0
        self.count = 0

    def observe(self, value: float) -> None:
        clamped = max(0.0, float(value))
        for idx, upper in enumerate(self.buckets):
            if clamped <= upper:
                self.counts[idx] += 1
        self.total += clamped
        self.count += 1


class ProductMetrics:
    """Low-cardinality Prometheus-compatible metrics registry (SPEC-16 PROC-08, LCH-05)."""

    def __init__(self) -> None:
        import threading

        self._lock = threading.Lock()
        self._jobs_queued: dict[str, int] = {k: 0 for k in sorted(_ALLOWED_KINDS)}
        self._worker_busy = 0
        self._worker_lease_expired_total = 0
        self._region_outcome_total: dict[str, int] = {
            s: 0 for s in sorted(_ALLOWED_REGION_STATUSES)
        }
        self._job_queue_wait = _HistogramData()
        self._region_stage_seconds: dict[tuple[str, str], _HistogramData] = {}
        self._export_seconds: dict[tuple[str, str, str], _HistogramData] = {}

    def set_jobs_queued(self, kind: str, value: int) -> None:
        if kind not in _ALLOWED_KINDS:
            return
        with self._lock:
            self._jobs_queued[kind] = max(0, int(value))

    def set_worker_busy(self, busy: int) -> None:
        with self._lock:
            self._worker_busy = max(0, int(busy))

    def inc_worker_busy(self, delta: int = 1) -> None:
        with self._lock:
            self._worker_busy = max(0, self._worker_busy + delta)

    def inc_worker_lease_expired(self, count: int = 1) -> None:
        if count <= 0:
            return
        with self._lock:
            self._worker_lease_expired_total += count

    def observe_job_queue_wait(self, seconds: float) -> None:
        with self._lock:
            self._job_queue_wait.observe(seconds)

    def observe_region_stage(self, stage: str, strategy: str, seconds: float) -> None:
        safe_stage = stage if stage in _ALLOWED_STAGES else "isolating"
        safe_strategy = strategy if strategy in _ALLOWED_STRATEGIES else "unknown"
        key = (safe_stage, safe_strategy)
        with self._lock:
            hist = self._region_stage_seconds.get(key)
            if hist is None:
                hist = _HistogramData()
                self._region_stage_seconds[key] = hist
            hist.observe(seconds)

    def inc_region_outcome(self, status: str) -> None:
        if status not in _ALLOWED_REGION_STATUSES:
            return
        with self._lock:
            self._region_outcome_total[status] = (
                self._region_outcome_total.get(status, 0) + 1
            )

    def observe_export(
        self, fmt: str, dpi: int | None, *, cache_hit: bool, seconds: float
    ) -> None:
        safe_fmt = fmt if fmt in _ALLOWED_EXPORT_FORMATS else "svg"
        dpi_str = (
            str(dpi) if dpi is not None and str(dpi) in _ALLOWED_EXPORT_DPIS else "none"
        )
        cache_str = "hit" if cache_hit else "miss"
        key = (safe_fmt, dpi_str, cache_str)
        with self._lock:
            hist = self._export_seconds.get(key)
            if hist is None:
                hist = _HistogramData()
                self._export_seconds[key] = hist
            hist.observe(seconds)

    def snapshot_dict(
        self,
        *,
        queued_override: Mapping[str, int] | None = None,
        busy_override: int | None = None,
    ) -> dict[str, Any]:
        """Return a structured JSON-safe summary with zero PII."""
        with self._lock:
            queued = dict(self._jobs_queued)
            if queued_override is not None:
                for k in _ALLOWED_KINDS:
                    queued[k] = max(0, int(queued_override.get(k, 0)))
            busy = (
                max(0, int(busy_override))
                if busy_override is not None
                else self._worker_busy
            )
            return {
                "jobs_queued": queued,
                "worker_busy": busy,
                "worker_lease_expired_total": self._worker_lease_expired_total,
                "region_outcome_total": dict(self._region_outcome_total),
                "job_queue_wait_seconds": {
                    "count": self._job_queue_wait.count,
                    "sum": self._job_queue_wait.total,
                },
                "region_stage_seconds": {
                    f"{stage}:{strategy}": {"count": h.count, "sum": h.total}
                    for (stage, strategy), h in sorted(
                        self._region_stage_seconds.items()
                    )
                },
                "export_seconds": {
                    f"{fmt}:{dpi}:{cache}": {"count": h.count, "sum": h.total}
                    for (fmt, dpi, cache), h in sorted(self._export_seconds.items())
                },
            }

    def render_prometheus(
        self,
        *,
        queued_override: Mapping[str, int] | None = None,
        busy_override: int | None = None,
    ) -> str:
        """Render Prometheus text exposition format (0.0.4) with low-cardinality labels."""
        lines: list[str] = []
        with self._lock:
            queued = dict(self._jobs_queued)
            if queued_override is not None:
                for k in _ALLOWED_KINDS:
                    queued[k] = max(0, int(queued_override.get(k, 0)))
            busy = (
                max(0, int(busy_override))
                if busy_override is not None
                else self._worker_busy
            )

            lines.append("# HELP jobs_queued Number of queued jobs by kind.")
            lines.append("# TYPE jobs_queued gauge")
            for kind in sorted(_ALLOWED_KINDS):
                lines.append(f'jobs_queued{{kind="{kind}"}} {queued.get(kind, 0)}')

            lines.append("# HELP worker_busy Number of currently running worker jobs.")
            lines.append("# TYPE worker_busy gauge")
            lines.append(f"worker_busy {busy}")

            lines.append(
                "# HELP worker_lease_expired_total Total worker job leases recovered after expiry."
            )
            lines.append("# TYPE worker_lease_expired_total counter")
            lines.append(
                f"worker_lease_expired_total {self._worker_lease_expired_total}"
            )

            lines.append(
                "# HELP region_outcome_total Total processed regions by outcome status."
            )
            lines.append("# TYPE region_outcome_total counter")
            for status in sorted(_ALLOWED_REGION_STATUSES):
                lines.append(
                    f'region_outcome_total{{status="{status}"}} {self._region_outcome_total.get(status, 0)}'
                )

            lines.append(
                "# HELP job_queue_wait_seconds Time spent waiting in queue before claim."
            )
            lines.append("# TYPE job_queue_wait_seconds histogram")
            _append_histogram(lines, "job_queue_wait_seconds", {}, self._job_queue_wait)

            lines.append(
                "# HELP region_stage_seconds Duration of region execution stages."
            )
            lines.append("# TYPE region_stage_seconds histogram")
            for (stage, strategy), hist in sorted(self._region_stage_seconds.items()):
                _append_histogram(
                    lines,
                    "region_stage_seconds",
                    {"stage": stage, "strategy": strategy},
                    hist,
                )

            lines.append("# HELP export_seconds Duration of export requests.")
            lines.append("# TYPE export_seconds histogram")
            for (fmt, dpi, cache), hist in sorted(self._export_seconds.items()):
                _append_histogram(
                    lines,
                    "export_seconds",
                    {"format": fmt, "dpi": dpi, "cache": cache},
                    hist,
                )

        return "\n".join(lines) + "\n"


def _append_histogram(
    lines: list[str],
    name: str,
    labels: Mapping[str, str],
    hist: _HistogramData,
) -> None:
    base = ",".join(f'{k}="{v}"' for k, v in labels.items())
    prefix = f"{base}," if base else ""
    for upper, cnt in zip(hist.buckets, hist.counts, strict=True):
        lines.append(f'{name}_bucket{{{prefix}le="{upper}"}} {cnt}')
    lines.append(f'{name}_bucket{{{prefix}le="+Inf"}} {hist.count}')
    if base:
        lines.append(f"{name}_sum{{{base}}} {hist.total}")
        lines.append(f"{name}_count{{{base}}} {hist.count}")
    else:
        lines.append(f"{name}_sum {hist.total}")
        lines.append(f"{name}_count {hist.count}")

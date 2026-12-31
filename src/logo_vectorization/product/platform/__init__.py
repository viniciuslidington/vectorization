"""Shared platform infrastructure without domain business logic (SPEC-14)."""

from .clock import Clock, FrozenClock, SystemClock
from .db import DatabasePool, fetch_all_dicts, fetch_one_dict, ip_prefix_from_str
from .errors import (
    ERROR_CODES_BY_NAME,
    ERROR_TABLE,
    AppError,
    ErrorDetailModel,
    ErrorEnvelopeModel,
    ErrorSpec,
    app_error_response,
    inject_error_documentation,
)
from .http import (
    extract_client_ip,
    install_v2_boundary,
    install_v2_cors,
    is_v2_or_health_path,
    mount_editor,
)
from .ids import IdGenerator, Uuid7Generator, new_uuid7
from .observability import (
    PRODUCT_LOGGER_NAME,
    JsonLogFormatter,
    get_product_logger,
    log_structured,
    pseudonymize_user_id,
    sanitize_log_fields,
    scrub_text,
)
from .outbox import OutboxHandler, OutboxProcessor, enqueue_outbox_event
from .ratelimit import (
    InMemoryRateLimiter,
    PostgresRateLimiter,
    RateLimiter,
    RateLimitResult,
)
from .sandbox import check_worker_sandbox

__all__ = [
    "AppError",
    "Clock",
    "DatabasePool",
    "ERROR_CODES_BY_NAME",
    "ERROR_TABLE",
    "ErrorDetailModel",
    "ErrorEnvelopeModel",
    "ErrorSpec",
    "FrozenClock",
    "IdGenerator",
    "InMemoryRateLimiter",
    "JsonLogFormatter",
    "OutboxHandler",
    "OutboxProcessor",
    "PRODUCT_LOGGER_NAME",
    "PostgresRateLimiter",
    "RateLimitResult",
    "RateLimiter",
    "SystemClock",
    "Uuid7Generator",
    "app_error_response",
    "check_worker_sandbox",
    "enqueue_outbox_event",
    "extract_client_ip",
    "fetch_all_dicts",
    "fetch_one_dict",
    "get_product_logger",
    "inject_error_documentation",
    "install_v2_boundary",
    "install_v2_cors",
    "ip_prefix_from_str",
    "is_v2_or_health_path",
    "log_structured",
    "mount_editor",
    "new_uuid7",
    "pseudonymize_user_id",
    "sanitize_log_fields",
    "scrub_text",
]

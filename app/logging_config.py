"""Structured JSON logging via structlog (docs/observability.md §2). Never use `print` in app code.

Every log event automatically carries the active OpenTelemetry `trace_id` (when a span is open),
so log lines are navigable to traces from Grafana (Loki <-> Tempo correlation).
"""

from __future__ import annotations

import logging
from typing import Any

import structlog

from app.config import Settings
from app.telemetry import current_trace_id


def _add_trace_id(logger: Any, method_name: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    trace_id = current_trace_id()
    if trace_id:
        event_dict["trace_id"] = trace_id
    return event_dict


def configure_logging(settings: Settings) -> None:
    """Configure structlog + stdlib logging to emit structured JSON on stdout."""
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    logging.basicConfig(format="%(message)s", level=level)

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            _add_trace_id,  # type: ignore[list-item]
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str) -> structlog.BoundLogger:
    return structlog.get_logger(name)

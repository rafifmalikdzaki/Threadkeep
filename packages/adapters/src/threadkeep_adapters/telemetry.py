"""Structured logging with redaction, Prometheus metrics, and optional OTLP tracing."""

from __future__ import annotations

import logging
from collections.abc import MutableMapping
from typing import Any

import structlog
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from prometheus_client import Counter, Gauge, Histogram

from threadkeep_adapters.config import ThreadkeepSettings
from threadkeep_core.policy import redact_secrets

# Strictly low-cardinality metric labels (no tenant_id, job_id, or operation_id)
JOBS_SUBMITTED = Counter("threadkeep_jobs_submitted_total", "Jobs submitted", ["status"])
OUTBOX_DELIVERED = Counter(
    "threadkeep_outbox_delivered_total", "Outbox events processed", ["outcome"]
)
OUTBOX_LAG_SECONDS = Gauge("threadkeep_outbox_lag_seconds", "Oldest pending outbox age in seconds")
OPERATIONS_EXECUTED = Counter(
    "threadkeep_operations_executed_total",
    "External tool operations executed",
    ["tool", "outcome"],
)
APPROVAL_BACKLOG = Gauge("threadkeep_approvals_pending", "Pending approval count")
STEP_DURATION_SECONDS = Histogram(
    "threadkeep_step_duration_seconds",
    "Decision/activity step duration in seconds",
    ["stage"],
)
BUDGET_EXHAUSTED = Counter(
    "threadkeep_budget_exhausted_total", "Budget exhaustion events", ["reason"]
)


def _redact_event_dict(
    _: Any, __: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    for key, val in list(event_dict.items()):
        if isinstance(val, str):
            event_dict[key] = redact_secrets(val)
    return event_dict


def configure_telemetry(service_name: str, settings: ThreadkeepSettings) -> None:
    """Configure structlog with redaction and optional OTLP tracing."""
    structlog.configure(
        processors=[
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.add_log_level,
            _redact_event_dict,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.INFO),
    )
    if settings.otel_enabled:
        resource = Resource.create({"service.name": service_name})
        provider = TracerProvider(resource=resource)
        exporter = OTLPSpanExporter(endpoint=settings.otel_endpoint, insecure=True)
        provider.add_span_processor(BatchSpanProcessor(exporter))
        trace.set_tracer_provider(provider)

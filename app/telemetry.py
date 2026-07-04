"""OpenTelemetry setup: one root span per request, child spans for retrieval/llm/postprocess
(docs/observability.md §3). Exports via OTLP to Tempo when configured; otherwise prints spans
to the console so tracing is visible even without a collector running locally.
"""

from __future__ import annotations

from opentelemetry import trace
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter
from opentelemetry.sdk.trace.export import SimpleSpanProcessor as _SimpleSpanProcessor
from opentelemetry.trace import Tracer

from app.config import Settings

_TRACER_NAME = "dtc-copilot"


def setup_telemetry(settings: Settings) -> TracerProvider:
    """Configure the global TracerProvider. Call once at application startup."""
    provider = TracerProvider(resource=Resource.create({SERVICE_NAME: settings.otel_service_name}))

    if settings.otel_exporter_otlp_endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        exporter = OTLPSpanExporter(endpoint=f"{settings.otel_exporter_otlp_endpoint}/v1/traces")
        provider.add_span_processor(BatchSpanProcessor(exporter))
    else:
        provider.add_span_processor(_SimpleSpanProcessor(ConsoleSpanExporter()))

    trace.set_tracer_provider(provider)
    return provider


def get_tracer() -> Tracer:
    return trace.get_tracer(_TRACER_NAME)


def current_trace_id() -> str | None:
    """Hex trace_id of the currently active span, for log/trace correlation. None if no span."""
    span = trace.get_current_span()
    context = span.get_span_context()
    if context is None or not context.is_valid:
        return None
    return format(context.trace_id, "032x")

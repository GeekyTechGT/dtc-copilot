"""Prometheus metrics catalog (docs/observability.md §1) -- the MUST list, exposed on GET /metrics.

Every requirement in the catalog maps 1:1 to a metric object here so main.py never has to
invent ad-hoc metric names inline.
"""

from __future__ import annotations

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

REQUESTS_TOTAL = Counter(
    "dtc_requests_total",
    "Number of requests served",
    labelnames=("endpoint", "status"),
)

QUERY_LATENCY_SECONDS = Histogram(
    "dtc_query_latency_seconds",
    "End-to-end request latency",
    labelnames=("endpoint",),
)

RETRIEVAL_LATENCY_SECONDS = Histogram(
    "dtc_retrieval_latency_seconds",
    "Latency of the RAG retrieval phase (embedding + Qdrant search)",
)

LLM_LATENCY_SECONDS = Histogram(
    "dtc_llm_latency_seconds",
    "Latency of the LLM call",
    labelnames=("provider", "model"),
)

TOKENS_TOTAL = Counter(
    "dtc_tokens_total",
    "Tokens consumed",
    labelnames=("type", "model"),
)

ESTIMATED_COST_EUR_TOTAL = Counter(
    "dtc_estimated_cost_eur_total",
    "Cumulative estimated cost in EUR",
    labelnames=("model",),
)

RETRIEVAL_HITS = Histogram(
    "dtc_retrieval_hits",
    "Number of relevant documents retrieved per query",
    buckets=(0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10),
)

TOOL_CALLS_TOTAL = Counter(
    "dtc_tool_calls_total",
    "Agent tool invocations",
    labelnames=("tool", "status"),
)

HALLUCINATION_FLAG_TOTAL = Counter(
    "dtc_hallucination_flag_total",
    "Responses flagged for citing a DTC code absent from the knowledge base",
)

ERRORS_TOTAL = Counter(
    "dtc_errors_total",
    "Application errors",
    labelnames=("type",),
)


def render_latest() -> tuple[bytes, str]:
    """Render the current metrics snapshot for GET /metrics."""
    return generate_latest(), CONTENT_TYPE_LATEST

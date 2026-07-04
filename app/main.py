"""FastAPI entrypoint: POST /query, GET /health, GET /metrics, MCP server, demo web UI.

Request flow (docs/architecture.md §3): retrieval (deterministic RAG) -> LLM (Agno agent,
which may itself call the same tools) -> postprocess (hallucination check) -> response.
Every phase is timed, traced (OpenTelemetry) and logged (structlog JSON).
"""

from __future__ import annotations

import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from agno.agent import Agent
from agno.run.base import RunStatus
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from fastmcp import FastMCP

from app import metrics as m
from app.agent import build_agent, make_explain_log, make_lookup_dtc, make_search_symptoms
from app.config import Settings, get_settings
from app.cost import estimate_cost_eur
from app.logging_config import configure_logging, get_logger
from app.rag import KnowledgeBase
from app.schemas import DTCInfo, LogExplanation, QueryRequest, QueryResponse, TokenUsage, extract_dtc_codes
from app.telemetry import get_tracer, setup_telemetry

STATIC_DIR = Path(__file__).parent / "static"

mcp = FastMCP("DTC Copilot")
mcp_app = mcp.http_app(path="/mcp")


def _tool_observability_hook(function_name: str, function_call, arguments: dict):  # noqa: ANN001
    """Agno tool_hook: wraps every agentic tool call in a span + dtc_tool_calls_total metric."""
    tracer = get_tracer()
    with tracer.start_as_current_span(f"tool:{function_name}") as span:
        span.set_attribute("dtc.tool.name", function_name)
        try:
            result = function_call(**arguments)
            m.TOOL_CALLS_TOTAL.labels(tool=function_name, status="success").inc()
            return result
        except Exception:
            m.TOOL_CALLS_TOTAL.labels(tool=function_name, status="error").inc()
            raise


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging(settings)
    setup_telemetry(settings)

    kb = KnowledgeBase(settings)
    kb.load_csv()

    lookup_dtc = make_lookup_dtc(kb)
    search_symptoms = make_search_symptoms(kb)
    explain_log = make_explain_log(kb)

    # Same tool implementations power both the agentic Agent and the MCP server (requirements.md §3.2).
    mcp.tool()(lookup_dtc)
    mcp.tool()(search_symptoms)
    mcp.tool()(explain_log)

    agent = build_agent(kb, settings)
    agent.tool_hooks = [_tool_observability_hook]

    app.state.settings = settings
    app.state.kb = kb
    app.state.agent = agent
    app.state.logger = get_logger("dtc_copilot")

    async with mcp_app.lifespan(app):
        yield


app = FastAPI(
    title="DTC Copilot",
    description="Diagnostic AI agent for automotive DTC codes, fully instrumented for LLMOps observability.",
    version="0.1.0",
    lifespan=lifespan,
)


def get_kb(request: Request) -> KnowledgeBase:
    return request.app.state.kb


def get_agent(request: Request) -> Agent:
    return request.app.state.agent


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def _build_prompt(question: str, retrieved: list, log_explanation: LogExplanation | None) -> str:
    parts = [question]

    if retrieved:
        parts.append("\nRelevant knowledge base entries (already retrieved -- ground your answer in these):")
        for hit in retrieved:
            dtc: DTCInfo = hit.dtc
            parts.append(
                f"- {dtc.code}: {dtc.description}. Subsystem: {dtc.subsystem}. "
                f"Symptoms: {dtc.typical_symptoms}. Causes: {dtc.common_causes}. "
                f"Diagnostic steps: {'; '.join(dtc.diagnostic_steps)}."
            )

    if log_explanation is not None:
        parts.append(f"\nProvided log fragment analysis: {log_explanation.summary}")

    return "\n".join(parts)


@app.post("/query", response_model=QueryResponse)
async def query(
    payload: QueryRequest,
    kb: Annotated[KnowledgeBase, Depends(get_kb)],
    agent: Annotated[Agent, Depends(get_agent)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> QueryResponse:
    tracer = get_tracer()
    logger = get_logger("dtc_copilot.query")
    request_start = time.perf_counter()

    with tracer.start_as_current_span("query") as root_span:
        root_span.set_attribute("dtc.question", payload.question)
        try:
            with tracer.start_as_current_span("retrieval"):
                retrieval_start = time.perf_counter()
                retrieved = kb.search(payload.question, top_k=settings.retrieval_top_k)
                m.RETRIEVAL_LATENCY_SECONDS.observe(time.perf_counter() - retrieval_start)
                m.RETRIEVAL_HITS.observe(len(retrieved))
                m.TOOL_CALLS_TOTAL.labels(tool="search_symptoms", status="success").inc()

                log_explanation: LogExplanation | None = None
                if payload.log:
                    log_explanation = make_explain_log(kb)(payload.log)
                    m.TOOL_CALLS_TOTAL.labels(tool="explain_log", status="success").inc()

            prompt = _build_prompt(payload.question, retrieved, log_explanation)

            with tracer.start_as_current_span("llm") as llm_span:
                llm_span.set_attribute("llm.provider", settings.llm_provider)
                llm_span.set_attribute("llm.model", settings.llm_model_id)
                llm_start = time.perf_counter()
                run_output = await agent.arun(prompt, stream=False)
                m.LLM_LATENCY_SECONDS.labels(
                    provider=settings.llm_provider, model=settings.llm_model_id
                ).observe(time.perf_counter() - llm_start)

            if run_output.status == RunStatus.error or run_output.metrics is None:
                # Some providers surface transport/auth failures as error-shaped message
                # content instead of raising -- RunStatus.error is Agno's own signal that the
                # run did not complete a real model turn. Treat it as a hard failure, not an answer.
                raise RuntimeError(
                    f"Agent run did not complete successfully (status={run_output.status}, "
                    f"provider={settings.llm_provider})."
                )

            answer = run_output.content if isinstance(run_output.content, str) else str(run_output.content)
            prompt_tokens = run_output.metrics.input_tokens
            completion_tokens = run_output.metrics.output_tokens

            with tracer.start_as_current_span("postprocess") as pp_span:
                codes_referenced = extract_dtc_codes(answer)
                if log_explanation:
                    for code in log_explanation.codes_found:
                        if code not in codes_referenced:
                            codes_referenced.append(code)
                codes_in_kb = [code for code in codes_referenced if kb.is_known(code)]
                hallucination_flag = len(codes_in_kb) < len(codes_referenced)
                pp_span.set_attribute("dtc.codes_referenced", codes_referenced)
                pp_span.set_attribute("dtc.hallucination", hallucination_flag)

            cost = estimate_cost_eur(
                settings.llm_provider, settings.llm_model_id, prompt_tokens, completion_tokens
            )

            m.TOKENS_TOTAL.labels(type="prompt", model=settings.llm_model_id).inc(prompt_tokens)
            m.TOKENS_TOTAL.labels(type="completion", model=settings.llm_model_id).inc(completion_tokens)
            m.ESTIMATED_COST_EUR_TOTAL.labels(model=settings.llm_model_id).inc(cost)
            if hallucination_flag:
                m.HALLUCINATION_FLAG_TOTAL.inc()

            latency_ms = int((time.perf_counter() - request_start) * 1000)
            m.REQUESTS_TOTAL.labels(endpoint="/query", status="success").inc()
            m.QUERY_LATENCY_SECONDS.labels(endpoint="/query").observe(latency_ms / 1000)

            logger.info(
                "query_completed",
                endpoint="/query",
                latency_ms=latency_ms,
                tokens_prompt=prompt_tokens,
                tokens_completion=completion_tokens,
                retrieval_hits=len(retrieved),
                hallucination_flag=hallucination_flag,
                codes_referenced=codes_referenced,
            )

            return QueryResponse(
                answer=answer,
                codes_referenced=codes_referenced,
                codes_in_kb=codes_in_kb,
                hallucination_flag=hallucination_flag,
                retrieval_hits=len(retrieved),
                latency_ms=latency_ms,
                tokens=TokenUsage(prompt=prompt_tokens, completion=completion_tokens),
                estimated_cost_eur=cost,
            )
        except HTTPException:
            raise
        except Exception as exc:
            m.ERRORS_TOTAL.labels(type=type(exc).__name__).inc()
            m.REQUESTS_TOTAL.labels(endpoint="/query", status="error").inc()
            logger.error("query_failed", error=str(exc))
            raise HTTPException(status_code=502, detail="Failed to process query.") from exc


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/metrics")
async def metrics_endpoint() -> Response:
    body, content_type = m.render_latest()
    return Response(content=body, media_type=content_type)


@app.get("/app")
async def web_app() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# Mounted last so it never shadows the routes declared above (Starlette matches in order).
app.mount("/", mcp_app)

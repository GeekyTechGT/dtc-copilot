"""The DTC Copilot agent: an Agno Agent wired to the 3 diagnostic tools.

The same plain-Python tool functions are used both as Agent tools (agentic tool-calling)
and as the MCP server's tool surface (see main.py) -- one implementation, two front doors,
per requirements.md §3.2.
"""

from __future__ import annotations

from collections.abc import Callable

from agno.agent import Agent
from agno.models.base import Model

from app.config import Settings, get_settings
from app.rag import KnowledgeBase
from app.schemas import DTCInfo, LogExplanation, extract_dtc_codes

INSTRUCTIONS = [
    "You are DTC Copilot, an assistant that explains OBD-II Diagnostic Trouble Codes (DTC).",
    "Always ground your answer in the knowledge base: use `lookup_dtc` for a specific code, "
    "`search_symptoms` when the user describes symptoms instead of a code, and `explain_log` "
    "when the user provides a raw DTC log fragment.",
    "If a code is not found in the knowledge base, say so explicitly instead of guessing its meaning.",
    "Be concise and structure diagnostic steps as a short numbered list.",
    "This is a demo system over synthetic data -- never claim it is safe to use for real vehicle repairs.",
]


def build_model(settings: Settings) -> Model:
    """Instantiate the configured LLM provider (docs/architecture.md §6)."""
    if settings.llm_provider == "groq":
        from agno.models.groq import Groq

        return Groq(id=settings.llm_model_id, api_key=settings.llm_api_key or None)
    if settings.llm_provider == "gemini":
        from agno.models.google import Gemini

        return Gemini(id=settings.llm_model_id, api_key=settings.llm_api_key or None)
    if settings.llm_provider == "openai":
        from agno.models.openai import OpenAIChat

        return OpenAIChat(id=settings.llm_model_id, api_key=settings.llm_api_key or None)
    if settings.llm_provider == "ollama":
        from agno.models.ollama import Ollama

        return Ollama(id=settings.llm_model_id, host=settings.ollama_host)
    raise ValueError(f"Unsupported LLM_PROVIDER: {settings.llm_provider!r}")


def make_lookup_dtc(kb: KnowledgeBase) -> Callable[[str], DTCInfo]:
    def lookup_dtc(code: str) -> DTCInfo:
        """Look up a single DTC code in the knowledge base.

        Args:
            code: The DTC code to look up, e.g. "P0301".

        Returns:
            The DTCInfo record: description, subsystem, symptoms, causes and diagnostic steps.
        """
        dtc = kb.get(code)
        if dtc is None:
            raise ValueError(f"Code {code.strip().upper()} was not found in the knowledge base.")
        return dtc

    return lookup_dtc


def make_search_symptoms(kb: KnowledgeBase) -> Callable[[str, int], list[DTCInfo]]:
    def search_symptoms(query: str, top_k: int = 5) -> list[DTCInfo]:
        """Semantic search for DTC codes matching a symptom or free-text description.

        Args:
            query: A natural-language description of the symptom, e.g. "rough idle and misfire".
            top_k: Maximum number of matching DTC records to return.

        Returns:
            The most semantically relevant DTCInfo records, best match first.
        """
        return [hit.dtc for hit in kb.search(query, top_k=top_k)]

    return search_symptoms


def make_explain_log(kb: KnowledgeBase) -> Callable[[str], LogExplanation]:
    def explain_log(log: str) -> LogExplanation:
        """Extract DTC codes from a raw log fragment and explain each one from the knowledge base.

        Args:
            log: A raw DTC log fragment (jsonl or text, see docs/data-spec.md §3).

        Returns:
            The codes found, their KB records (for known codes), any unknown codes, and a summary.
        """
        codes_found = extract_dtc_codes(log)
        known: list[DTCInfo] = []
        unknown: list[str] = []
        for code in codes_found:
            dtc = kb.get(code)
            if dtc is not None:
                known.append(dtc)
            else:
                unknown.append(code)

        summary = _build_log_summary(codes_found, known, unknown)
        return LogExplanation(
            codes_found=codes_found,
            known_codes=known,
            unknown_codes=unknown,
            summary=summary,
        )

    return explain_log


def _build_log_summary(codes_found: list[str], known: list[DTCInfo], unknown: list[str]) -> str:
    if not codes_found:
        return "No DTC codes were found in the provided log."

    parts = [f"Found {len(codes_found)} DTC code(s): {', '.join(codes_found)}."]
    for dtc in known:
        parts.append(f"{dtc.code} - {dtc.description} (likely causes: {dtc.common_causes or 'n/a'}).")
    if unknown:
        parts.append(
            f"{', '.join(unknown)} could not be matched against the knowledge base "
            "and may be manufacturer-specific or invalid."
        )
    return " ".join(parts)


def build_agent(kb: KnowledgeBase, settings: Settings | None = None) -> Agent:
    """Assemble the DTC Copilot Agno Agent, wired to the KB-backed tools."""
    settings = settings or get_settings()
    return Agent(
        name="DTC Copilot",
        model=build_model(settings),
        tools=[make_lookup_dtc(kb), make_search_symptoms(kb), make_explain_log(kb)],
        instructions=INSTRUCTIONS,
        markdown=True,
    )

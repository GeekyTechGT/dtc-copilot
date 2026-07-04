"""Pydantic models: the data contracts for the RAG pipeline, the agent tools and the API.

Keeping these in one module (rather than scattering TypedDicts/dicts across the codebase)
is what lets `rag.py`, `agent.py` and `main.py` stay decoupled: each depends on the schema,
not on each other's internals.
"""

from __future__ import annotations

import re
from enum import StrEnum

from pydantic import BaseModel, Field, field_validator

_DTC_CODE_PATTERN = re.compile(r"\b([PBCU][0-9][0-9A-Fa-f]{3})\b")


class Severity(StrEnum):
    low = "low"
    medium = "medium"
    high = "high"


class DTCSystem(StrEnum):
    powertrain = "P"
    body = "B"
    chassis = "C"
    network = "U"


class DTCInfo(BaseModel):
    """A single DTC record from the knowledge base (docs/data-spec.md §2)."""

    code: str
    description: str
    system: DTCSystem
    is_generic: bool
    subsystem: str = ""
    category: str = ""
    typical_symptoms: str = ""
    common_causes: str = ""
    diagnostic_steps: list[str] = Field(default_factory=list)
    severity: Severity | None = None

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        return value.strip().upper()

    @classmethod
    def from_csv_row(cls, row: dict[str, str]) -> DTCInfo:
        steps_raw = row.get("diagnostic_steps", "") or ""
        severity_raw = (row.get("severity") or "").strip().lower() or None
        return cls(
            code=row["code"],
            description=row.get("description", ""),
            system=DTCSystem(row["code"].strip().upper()[0]),
            is_generic=str(row.get("is_generic", "")).strip().lower() in {"true", "1", "yes"},
            subsystem=row.get("subsystem", "") or "",
            category=row.get("category", "") or "",
            typical_symptoms=row.get("typical_symptoms", "") or "",
            common_causes=row.get("common_causes", "") or "",
            diagnostic_steps=[s.strip() for s in steps_raw.split(";") if s.strip()],
            severity=Severity(severity_raw) if severity_raw else None,
        )

    def to_embedding_text(self) -> str:
        """Concatenate the fields that matter for semantic retrieval (data-spec.md §2 note)."""
        parts = [
            self.code,
            self.description,
            self.subsystem,
            self.typical_symptoms,
            self.common_causes,
            "; ".join(self.diagnostic_steps),
        ]
        return " | ".join(p for p in parts if p)


class RetrievedDTC(BaseModel):
    """A DTCInfo plus its retrieval similarity score."""

    dtc: DTCInfo
    score: float


class FreezeFrame(BaseModel):
    engine_rpm: int
    vehicle_speed_kmh: int
    coolant_temp_c: int
    engine_load_pct: int
    fuel_trim_pct: float


class LogEvent(BaseModel):
    timestamp: str
    code: str
    status: str
    freeze_frame: FreezeFrame | None = None


class LogExplanation(BaseModel):
    """Result of the `explain_log` tool (requirements.md §3.2)."""

    codes_found: list[str]
    known_codes: list[DTCInfo]
    unknown_codes: list[str]
    summary: str


def extract_dtc_codes(text: str) -> list[str]:
    """Pull DTC-shaped tokens (e.g. P0301) out of free text, order-preserved, de-duplicated."""
    seen: dict[str, None] = {}
    for match in _DTC_CODE_PATTERN.finditer(text):
        seen.setdefault(match.group(1).upper(), None)
    return list(seen.keys())


class TokenUsage(BaseModel):
    prompt: int = 0
    completion: int = 0


class QueryRequest(BaseModel):
    question: str
    log: str | None = None


class QueryResponse(BaseModel):
    """The `POST /query` response contract (requirements.md §3.1)."""

    answer: str
    codes_referenced: list[str]
    codes_in_kb: list[str]
    hallucination_flag: bool
    retrieval_hits: int
    latency_ms: int
    tokens: TokenUsage
    estimated_cost_eur: float

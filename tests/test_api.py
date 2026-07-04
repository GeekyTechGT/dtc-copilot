from types import SimpleNamespace

import pytest
from agno.run.base import RunStatus
from fastapi.testclient import TestClient

from app.main import app, get_agent, get_kb
from app.schemas import DTCInfo, DTCSystem, RetrievedDTC

P0301 = DTCInfo(
    code="P0301",
    description="Cylinder 1 Misfire Detected",
    system=DTCSystem.powertrain,
    is_generic=True,
    subsystem="Ignition / Misfire",
    category="Ignition System",
    typical_symptoms="rough idle, hesitation",
    common_causes="faulty spark plug, failing ignition coil",
    diagnostic_steps=["Inspect spark plug", "Swap coil to isolate fault"],
    severity="medium",
)


class FakeKnowledgeBase:
    def __init__(self, dtcs: list[DTCInfo]):
        self._by_code = {d.code: d for d in dtcs}

    def get(self, code: str) -> DTCInfo | None:
        return self._by_code.get(code.strip().upper())

    def is_known(self, code: str) -> bool:
        return self.get(code) is not None

    def search(self, query: str, top_k: int = 5) -> list[RetrievedDTC]:
        return [RetrievedDTC(dtc=d, score=0.9) for d in list(self._by_code.values())[:top_k]]


class FakeAgent:
    def __init__(self, answer: str, prompt_tokens: int = 120, completion_tokens: int = 40):
        self._answer = answer
        self._metrics = SimpleNamespace(input_tokens=prompt_tokens, output_tokens=completion_tokens)

    async def arun(self, message: str, stream: bool = False):
        return SimpleNamespace(content=self._answer, metrics=self._metrics, status=RunStatus.completed)


class FailingFakeAgent:
    """Simulates a provider that surfaces auth/transport failures as error-shaped content
    instead of raising (observed with an invalid Groq API key)."""

    async def arun(self, message: str, stream: bool = False):
        return SimpleNamespace(
            content='{"error":{"message":"Invalid API Key","code":"invalid_api_key"}}',
            metrics=None,
            status=RunStatus.error,
        )


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def test_health_endpoint(client: TestClient):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_metrics_endpoint_exposes_prometheus_text(client: TestClient):
    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert "dtc_hallucination_flag_total" in resp.text
    assert "dtc_retrieval_hits" in resp.text


def test_query_grounded_answer_is_not_flagged_as_hallucination(client: TestClient):
    app.dependency_overrides[get_kb] = lambda: FakeKnowledgeBase([P0301])
    app.dependency_overrides[get_agent] = lambda: FakeAgent(
        "P0301 means Cylinder 1 Misfire Detected. Inspect the spark plug and ignition coil."
    )

    resp = client.post("/query", json={"question": "What does P0301 mean?", "log": None})

    assert resp.status_code == 200
    body = resp.json()
    assert body["codes_referenced"] == ["P0301"]
    assert body["codes_in_kb"] == ["P0301"]
    assert body["hallucination_flag"] is False
    assert body["retrieval_hits"] == 1
    assert body["tokens"] == {"prompt": 120, "completion": 40}
    assert body["estimated_cost_eur"] > 0
    assert body["latency_ms"] >= 0


def test_query_flags_hallucination_for_code_absent_from_kb(client: TestClient):
    app.dependency_overrides[get_kb] = lambda: FakeKnowledgeBase([P0301])
    app.dependency_overrides[get_agent] = lambda: FakeAgent(
        "This looks like P9999, a rare manufacturer-specific code."
    )

    resp = client.post("/query", json={"question": "What about this weird code?", "log": None})

    assert resp.status_code == 200
    body = resp.json()
    assert body["codes_referenced"] == ["P9999"]
    assert body["codes_in_kb"] == []
    assert body["hallucination_flag"] is True


def test_query_with_log_merges_codes_found_in_log(client: TestClient):
    app.dependency_overrides[get_kb] = lambda: FakeKnowledgeBase([P0301])
    app.dependency_overrides[get_agent] = lambda: FakeAgent("The log shows an active misfire on cylinder 1.")

    resp = client.post(
        "/query",
        json={"question": "Explain this log", "log": "DTC P0301 ACTIVE rpm=2450 speed=72"},
    )

    assert resp.status_code == 200
    body = resp.json()
    assert "P0301" in body["codes_referenced"]
    assert body["hallucination_flag"] is False


def test_query_returns_502_when_agent_run_fails(client: TestClient):
    app.dependency_overrides[get_kb] = lambda: FakeKnowledgeBase([P0301])
    app.dependency_overrides[get_agent] = lambda: FailingFakeAgent()

    resp = client.post("/query", json={"question": "What does P0301 mean?", "log": None})

    assert resp.status_code == 502

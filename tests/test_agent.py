from types import SimpleNamespace

import pytest

from app.agent import build_agent, build_model, make_explain_log, make_lookup_dtc, make_search_symptoms
from app.config import Settings
from app.schemas import DTCInfo, DTCSystem, RetrievedDTC


class FakeKnowledgeBase:
    """Minimal duck-typed KB double -- keeps agent.py tests independent of Qdrant/CSV I/O."""

    def __init__(self, dtcs: list[DTCInfo]):
        self._by_code = {d.code: d for d in dtcs}

    def get(self, code: str) -> DTCInfo | None:
        return self._by_code.get(code.strip().upper())

    def search(self, query: str, top_k: int = 5) -> list[RetrievedDTC]:
        return [RetrievedDTC(dtc=d, score=1.0) for d in list(self._by_code.values())[:top_k]]


@pytest.fixture
def sample_dtc() -> DTCInfo:
    return DTCInfo(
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


def test_make_lookup_dtc_found(sample_dtc: DTCInfo):
    lookup_dtc = make_lookup_dtc(FakeKnowledgeBase([sample_dtc]))
    assert lookup_dtc("p0301").code == "P0301"


def test_make_lookup_dtc_not_found_raises(sample_dtc: DTCInfo):
    lookup_dtc = make_lookup_dtc(FakeKnowledgeBase([sample_dtc]))
    with pytest.raises(ValueError, match="P9999"):
        lookup_dtc("P9999")


def test_make_search_symptoms_delegates_to_kb(sample_dtc: DTCInfo):
    search_symptoms = make_search_symptoms(FakeKnowledgeBase([sample_dtc]))
    assert search_symptoms("misfire", top_k=1) == [sample_dtc]


def test_make_explain_log_splits_known_and_unknown_codes(sample_dtc: DTCInfo):
    explain_log = make_explain_log(FakeKnowledgeBase([sample_dtc]))
    result = explain_log("DTC P0301 ACTIVE rpm=2000 ... DTC P9999 ACTIVE rpm=1000 ...")

    assert result.codes_found == ["P0301", "P9999"]
    assert result.known_codes == [sample_dtc]
    assert result.unknown_codes == ["P9999"]
    assert "P0301" in result.summary
    assert "P9999" in result.summary


def test_make_explain_log_no_codes_found():
    explain_log = make_explain_log(FakeKnowledgeBase([]))
    result = explain_log("engine running fine, no faults")
    assert result.codes_found == []
    assert "No DTC codes" in result.summary


def test_build_model_groq_returns_groq_model():
    from agno.models.groq import Groq

    settings = Settings(llm_provider="groq", llm_model_id="llama-3.3-70b-versatile", llm_api_key="test-key")
    model = build_model(settings)
    assert isinstance(model, Groq)
    assert model.id == "llama-3.3-70b-versatile"


def test_build_model_gemini_returns_gemini_model():
    from agno.models.google import Gemini

    settings = Settings(llm_provider="gemini", llm_model_id="gemini-2.0-flash", llm_api_key="test-key")
    model = build_model(settings)
    assert isinstance(model, Gemini)


def test_build_model_openai_returns_openai_model():
    from agno.models.openai import OpenAIChat

    settings = Settings(llm_provider="openai", llm_model_id="gpt-4o-mini", llm_api_key="test-key")
    model = build_model(settings)
    assert isinstance(model, OpenAIChat)
    assert model.id == "gpt-4o-mini"


def test_build_model_ollama_returns_ollama_model_with_configured_host():
    from agno.models.ollama import Ollama

    settings = Settings(llm_provider="ollama", llm_model_id="llama3.1", ollama_host="http://localhost:11434")
    model = build_model(settings)
    assert isinstance(model, Ollama)
    assert model.id == "llama3.1"
    assert model.host == "http://localhost:11434"


def test_build_model_unsupported_provider_raises():
    fake_settings = SimpleNamespace(llm_provider="unsupported", llm_model_id="x", llm_api_key="k")
    with pytest.raises(ValueError, match="Unsupported LLM_PROVIDER"):
        build_model(fake_settings)  # type: ignore[arg-type]


def test_build_agent_attaches_all_three_tools(sample_dtc: DTCInfo):
    settings = Settings(llm_provider="groq", llm_model_id="llama-3.3-70b-versatile", llm_api_key="test-key")
    agent = build_agent(FakeKnowledgeBase([sample_dtc]), settings)
    assert agent.tools is not None
    assert len(agent.tools) == 3
    assert agent.instructions

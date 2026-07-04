import socket

import pytest

from app.config import Settings
from app.rag import KnowledgeBase, load_dtc_csv
from app.schemas import DTCSystem


def _qdrant_reachable(url: str) -> bool:
    host_port = url.split("//", 1)[-1]
    host, _, port = host_port.partition(":")
    try:
        with socket.create_connection((host, int(port or 6333)), timeout=0.5):
            return True
    except OSError:
        return False


@pytest.fixture(scope="module")
def settings() -> Settings:
    return Settings(qdrant_collection="dtc-test")


@pytest.fixture(scope="module")
def qdrant_available(settings: Settings) -> bool:
    return _qdrant_reachable(settings.qdrant_url)


def test_load_dtc_csv_parses_known_code():
    dtcs = load_dtc_csv(Settings().data_path)
    by_code = {d.code: d for d in dtcs}
    assert "P0301" in by_code
    p0301 = by_code["P0301"]
    assert p0301.system == DTCSystem.powertrain
    assert p0301.is_generic is True
    assert "misfire" in p0301.description.lower()
    assert len(p0301.diagnostic_steps) >= 2


def test_dtc_info_to_embedding_text_includes_key_fields():
    dtcs = load_dtc_csv(Settings().data_path)
    p0301 = next(d for d in dtcs if d.code == "P0301")
    text = p0301.to_embedding_text()
    assert "P0301" in text
    assert p0301.description in text


def test_knowledge_base_get_exact_lookup(settings: Settings):
    kb = KnowledgeBase(settings)
    dtc = kb.get("p0301")  # lower-case on purpose: normalization
    assert dtc is not None
    assert dtc.code == "P0301"


def test_knowledge_base_get_unknown_code_returns_none(settings: Settings):
    kb = KnowledgeBase(settings)
    assert kb.get("P9999") is None
    assert kb.is_known("P9999") is False


def test_knowledge_base_ingest_and_search(settings: Settings, qdrant_available: bool):
    if not qdrant_available:
        pytest.skip(f"Qdrant not reachable at {settings.qdrant_url}")

    kb = KnowledgeBase(settings)
    kb.ingest()
    assert kb.count() > 0

    results = kb.search("engine misfire rough idle", top_k=3)
    assert len(results) > 0
    assert any(r.dtc.code.startswith("P03") for r in results)
    assert all(0.0 <= r.score <= 1.0001 for r in results)

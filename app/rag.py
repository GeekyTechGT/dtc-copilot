"""RAG pipeline: ingest the DTC knowledge base into Qdrant and retrieve from it.

Embeddings are generated locally with fastembed (zero cost, zero network latency) --
the LLM call in `agent.py` is the only external, metered dependency (docs/architecture.md §5).
"""

from __future__ import annotations

import csv
import logging
import uuid
from pathlib import Path

from fastembed import TextEmbedding
from qdrant_client import QdrantClient
from qdrant_client.http import models

from app.config import Settings, get_settings
from app.schemas import DTCInfo, DTCSystem, RetrievedDTC

logger = logging.getLogger(__name__)

# Stable namespace so point IDs (uuid5 of the code) never change across runs -> idempotent ingest.
_POINT_ID_NAMESPACE = uuid.UUID("8f1a1e3a-9b1c-4b8e-9f3a-1f7f9d6b2c11")


def _point_id(code: str) -> str:
    return str(uuid.uuid5(_POINT_ID_NAMESPACE, code))


def load_dtc_csv(path: Path) -> list[DTCInfo]:
    """Parse data/dtc_codes.csv into DTCInfo records (docs/data-spec.md §2)."""
    with path.open(encoding="utf-8") as f:
        reader = csv.DictReader(f)
        return [DTCInfo.from_csv_row(row) for row in reader]


def _dtc_to_payload(dtc: DTCInfo) -> dict:
    return {
        "code": dtc.code,
        "description": dtc.description,
        "system": dtc.system.value,
        "is_generic": dtc.is_generic,
        "subsystem": dtc.subsystem,
        "category": dtc.category,
        "typical_symptoms": dtc.typical_symptoms,
        "common_causes": dtc.common_causes,
        "diagnostic_steps": dtc.diagnostic_steps,
        "severity": dtc.severity.value if dtc.severity else None,
    }


def _payload_to_dtc(payload: dict) -> DTCInfo:
    return DTCInfo(
        code=payload["code"],
        description=payload.get("description", ""),
        system=DTCSystem(payload["system"]),
        is_generic=bool(payload.get("is_generic", False)),
        subsystem=payload.get("subsystem", "") or "",
        category=payload.get("category", "") or "",
        typical_symptoms=payload.get("typical_symptoms", "") or "",
        common_causes=payload.get("common_causes", "") or "",
        diagnostic_steps=payload.get("diagnostic_steps") or [],
        severity=payload.get("severity"),
    )


class KnowledgeBase:
    """Facade over the DTC knowledge base: exact lookup (in-memory) + semantic search (Qdrant).

    Exact-code lookups (`lookup_dtc`, hallucination checks) never need a network round trip:
    the CSV is small enough to keep fully in memory. Only `search_symptoms` hits Qdrant.
    """

    def __init__(self, settings: Settings | None = None):
        self._settings = settings or get_settings()
        cache_dir = str(self._settings.embedding_cache_dir) if self._settings.embedding_cache_dir else None
        self._embedder = TextEmbedding(model_name=self._settings.embedding_model, cache_dir=cache_dir)
        self._client = QdrantClient(url=self._settings.qdrant_url)
        self._by_code: dict[str, DTCInfo] = {}

    @property
    def collection(self) -> str:
        return self._settings.qdrant_collection

    def load_csv(self, path: Path | None = None) -> list[DTCInfo]:
        """Load (or reload) the KB CSV into the in-memory exact-lookup index."""
        dtcs = load_dtc_csv(path or self._settings.data_path)
        self._by_code = {dtc.code: dtc for dtc in dtcs}
        return dtcs

    def get(self, code: str) -> DTCInfo | None:
        """Exact lookup by code (`lookup_dtc` tool). Loads the CSV on first use."""
        if not self._by_code:
            self.load_csv()
        return self._by_code.get(code.strip().upper())

    def is_known(self, code: str) -> bool:
        return self.get(code) is not None

    def ensure_collection(self) -> None:
        if self._client.collection_exists(self.collection):
            return
        dim = len(next(self._embedder.embed(["dimension probe"])))  # type: ignore[call-overload]
        self._client.create_collection(
            collection_name=self.collection,
            vectors_config=models.VectorParams(size=dim, distance=models.Distance.COSINE),
        )

    def ingest(self, dtcs: list[DTCInfo] | None = None) -> int:
        """Embed and upsert the KB into Qdrant. Idempotent: point IDs are derived from `code`."""
        dtcs = dtcs if dtcs is not None else self.load_csv()
        self.ensure_collection()

        texts = [dtc.to_embedding_text() for dtc in dtcs]
        vectors = list(self._embedder.embed(texts))

        points = [
            models.PointStruct(id=_point_id(dtc.code), vector=vector.tolist(), payload=_dtc_to_payload(dtc))
            for dtc, vector in zip(dtcs, vectors, strict=True)
        ]
        self._client.upsert(collection_name=self.collection, points=points, wait=True)
        logger.info("ingested %d DTC records into collection %r", len(points), self.collection)
        return len(points)

    def search(self, query: str, top_k: int | None = None) -> list[RetrievedDTC]:
        """Semantic search over the KB (`search_symptoms` tool)."""
        top_k = top_k or self._settings.retrieval_top_k
        query_vector = next(self._embedder.embed([query]))  # type: ignore[call-overload]
        results = self._client.query_points(
            collection_name=self.collection,
            query=query_vector.tolist(),
            limit=top_k,
            with_payload=True,
        ).points
        return [RetrievedDTC(dtc=_payload_to_dtc(r.payload), score=r.score) for r in results if r.payload]

    def count(self) -> int:
        return self._client.count(collection_name=self.collection, exact=True).count


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Ingest the DTC knowledge base into Qdrant.")
    parser.add_argument("--ingest", action="store_true", help="Run the ingest.")
    args = parser.parse_args()

    if args.ingest:
        kb = KnowledgeBase()
        count = kb.ingest()
        print(f"Ingested {count} DTC records into collection '{kb.collection}'.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

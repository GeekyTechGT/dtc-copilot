"""Application settings, loaded from environment variables (see .env.example)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Central configuration. Never hardcode secrets: they arrive via env / K8s Secret."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- LLM provider ---
    llm_provider: Literal["groq", "gemini", "openai", "ollama"] = "groq"
    llm_model_id: str = "llama-3.3-70b-versatile"
    llm_api_key: str = ""
    # Only used when llm_provider="ollama" (a local Ollama server, no API key needed).
    ollama_host: str = "http://localhost:11434"

    # --- Vector store ---
    qdrant_url: str = "http://localhost:6333"
    qdrant_collection: str = "dtc"

    # --- Embeddings ---
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    # None -> fastembed's own default (a system temp dir). Set explicitly in Docker so the
    # model pre-warmed at build time (see Dockerfile) survives into the runtime image layer.
    embedding_cache_dir: Path | None = None

    # --- Tracing ---
    otel_exporter_otlp_endpoint: str = ""
    otel_service_name: str = "dtc-copilot"

    # --- Logging ---
    log_level: str = "INFO"

    # --- Data ---
    data_path: Path = REPO_ROOT / "data" / "dtc_codes.csv"

    # --- Retrieval ---
    retrieval_top_k: int = 5


@lru_cache
def get_settings() -> Settings:
    """Cached settings singleton -- read once per process."""
    return Settings()

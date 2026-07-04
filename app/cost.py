"""Per-model cost estimation (docs/observability.md §1.2).

For hosted providers (Groq, Gemini, OpenAI) we compute cost against public list prices even
when a free tier applies: seeing "what this would cost in production" in the dashboard is the
point. For a self-hosted provider (Ollama) there is no per-token vendor price to project --
cost is always €0 there, by construction, not a free-tier discount on a paid list price.
Prices are approximate (checked at writing time) and expressed in EUR per 1,000 tokens.
"""

from __future__ import annotations

from dataclasses import dataclass

# Illustrative USD->EUR rate used to convert public list prices. Not live FX data.
_USD_TO_EUR = 0.92

# Self-hosted: no vendor list price applies.
OLLAMA_PROVIDER = "ollama"


@dataclass(frozen=True)
class ModelPricing:
    input_eur_per_1k: float
    output_eur_per_1k: float


FREE_PRICING = ModelPricing(input_eur_per_1k=0.0, output_eur_per_1k=0.0)


def _usd_per_million_to_eur_per_1k(
    input_usd_per_million: float,
    output_usd_per_million: float,
) -> ModelPricing:
    return ModelPricing(
        input_eur_per_1k=round(input_usd_per_million / 1000 * _USD_TO_EUR, 6),
        output_eur_per_1k=round(output_usd_per_million / 1000 * _USD_TO_EUR, 6),
    )


# Public list prices (USD / 1M tokens) at time of writing. Only actually billed if you point
# LLM_PROVIDER at a paid-tier key -- used to make "what this would cost in production" visible.
PRICING_TABLE: dict[str, ModelPricing] = {
    "llama-3.3-70b-versatile": _usd_per_million_to_eur_per_1k(0.59, 0.79),
    "llama-3.1-8b-instant": _usd_per_million_to_eur_per_1k(0.05, 0.08),
    "openai/gpt-oss-120b": _usd_per_million_to_eur_per_1k(0.15, 0.60),
    "gemini-2.5-flash": _usd_per_million_to_eur_per_1k(0.30, 2.50),
    "gemini-2.0-flash": _usd_per_million_to_eur_per_1k(0.10, 0.40),
    "gemini-1.5-flash": _usd_per_million_to_eur_per_1k(0.075, 0.30),
    "gpt-4o": _usd_per_million_to_eur_per_1k(2.50, 10.00),
    "gpt-4o-mini": _usd_per_million_to_eur_per_1k(0.15, 0.60),
    "gpt-4.1": _usd_per_million_to_eur_per_1k(2.00, 8.00),
    "gpt-4.1-mini": _usd_per_million_to_eur_per_1k(0.40, 1.60),
    "gpt-5.4-mini": _usd_per_million_to_eur_per_1k(0.25, 2.00),
}

DEFAULT_PRICING = _usd_per_million_to_eur_per_1k(0.50, 1.00)


def get_pricing(provider: str, model_id: str) -> ModelPricing:
    if provider == OLLAMA_PROVIDER:
        return FREE_PRICING
    return PRICING_TABLE.get(model_id, DEFAULT_PRICING)


def estimate_cost_eur(provider: str, model_id: str, prompt_tokens: int, completion_tokens: int) -> float:
    """Estimate the EUR cost of a single request from its token usage."""
    pricing = get_pricing(provider, model_id)
    input_cost = (prompt_tokens / 1000) * pricing.input_eur_per_1k
    output_cost = (completion_tokens / 1000) * pricing.output_eur_per_1k
    return round(input_cost + output_cost, 8)

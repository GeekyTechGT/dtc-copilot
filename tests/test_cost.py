import pytest

from app.cost import DEFAULT_PRICING, FREE_PRICING, estimate_cost_eur, get_pricing


def test_get_pricing_known_model_returns_specific_entry():
    pricing = get_pricing("groq", "llama-3.3-70b-versatile")
    assert pricing.input_eur_per_1k > 0
    assert pricing.output_eur_per_1k > 0


def test_get_pricing_known_openai_model_returns_specific_entry():
    pricing = get_pricing("openai", "gpt-4o-mini")
    assert pricing.input_eur_per_1k > 0
    assert pricing.output_eur_per_1k > 0


def test_get_pricing_unknown_model_falls_back_to_default():
    assert get_pricing("groq", "some-unknown-model-xyz") == DEFAULT_PRICING


def test_get_pricing_ollama_is_always_free_regardless_of_model():
    assert get_pricing("ollama", "llama3.1") == FREE_PRICING
    assert get_pricing("ollama", "some-unknown-model-xyz") == FREE_PRICING


def test_estimate_cost_eur_scales_with_tokens():
    cost_small = estimate_cost_eur("groq", "llama-3.3-70b-versatile", prompt_tokens=100, completion_tokens=50)
    cost_large = estimate_cost_eur(
        "groq", "llama-3.3-70b-versatile", prompt_tokens=1000, completion_tokens=500
    )
    assert cost_small > 0
    assert cost_large == pytest.approx(cost_small * 10, rel=1e-6)


def test_estimate_cost_eur_zero_tokens_is_zero():
    assert estimate_cost_eur("groq", "llama-3.3-70b-versatile", 0, 0) == 0.0


def test_estimate_cost_eur_ollama_is_zero_even_with_many_tokens():
    assert estimate_cost_eur("ollama", "llama3.1", 100_000, 50_000) == 0.0

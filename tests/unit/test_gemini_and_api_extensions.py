"""Unit tests for Gemini 3 Flash model adapter configuration and cost calculation."""

from __future__ import annotations

from decimal import Decimal

import pytest

from threadkeep_adapters import PydanticAIGeminiModelAdapter, ThreadkeepSettings


@pytest.mark.unit
def test_gemini_adapter_requires_api_key_and_computes_flash_pricing() -> None:
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        PydanticAIGeminiModelAdapter(api_key="")

    adapter = PydanticAIGeminiModelAdapter(
        api_key="test-key-placeholder",
        model_name="gemini-3-flash-preview",
        thinking_level="low",
    )
    assert adapter.model_name == "gemini-3-flash-preview"
    assert adapter.thinking_level == "low"
    assert Decimal("0.50") == adapter.INPUT_USD_PER_MILLION
    assert Decimal("3.00") == adapter.OUTPUT_USD_PER_MILLION


@pytest.mark.unit
def test_settings_default_gemini_model_for_long_horizon_agentic_tasks() -> None:
    s = ThreadkeepSettings(model_provider="gemini", gemini_api_key="placeholder")
    assert s.gemini_model == "gemini-3-flash-preview"
    assert s.gemini_thinking_level == "low"

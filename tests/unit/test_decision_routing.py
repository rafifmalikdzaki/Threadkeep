"""Public route choices are narrow and resolved identically on API and worker."""

from dataclasses import replace

import pytest
from pydantic import ValidationError

from threadkeep_adapters.config import ThreadkeepSettings
from threadkeep_adapters.routing import decision_targets, resolve_route, validate_route
from threadkeep_core.routing import DecisionChoice

CONFIG = ThreadkeepSettings(
    enable_live_decisions=True, mistral_api_key="test", gemini_api_key="test"
)


def test_local_launcher_only_exposes_interactive_choices_on_loopback(monkeypatch):
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.delenv("THREADKEEP_ENABLE_LIVE_DECISIONS", raising=False)
    monkeypatch.setenv("THREADKEEP_INTERACTIVE_DESKTOP", "true")
    monkeypatch.setenv("THREADKEEP_API_HOST", "127.0.0.1")
    monkeypatch.setenv("THREADKEEP_ENV", "development")
    monkeypatch.setenv("THREADKEEP_AUTH_MODE", "local_dev")
    assert ThreadkeepSettings.from_env().enable_live_decisions
    monkeypatch.setenv("THREADKEEP_API_HOST", "0.0.0.0")
    assert not ThreadkeepSettings.from_env().enable_live_decisions
    monkeypatch.setenv("THREADKEEP_API_HOST", "localhost")
    monkeypatch.setenv("THREADKEEP_ENABLE_LIVE_DECISIONS", "false")
    assert not ThreadkeepSettings.from_env().enable_live_decisions


def test_pins_and_policy_are_independent_of_chat() -> None:
    assert list(
        decision_targets(replace(CONFIG, enable_live_chat=True, enable_live_decisions=False))
    ) == ["fixture"]
    assert resolve_route(CONFIG).live is False
    route = resolve_route(CONFIG, DecisionChoice(primary="mistral-nano", fallback="gemini"))
    assert [(m.name, m.thinking) for m in route.targets] == [
        ("mistral-5-nano", None),
        ("gemini-3-flash-preview", "low"),
    ]
    assert "test" not in route.model_dump_json()
    assert (
        resolve_route(replace(CONFIG, model_provider="mistral")).choice().fallback
        == "mistral-flash"
    )
    assert (
        resolve_route(replace(CONFIG, model_provider="gemini")).choice().fallback == "gemini-medium"
    )
    with pytest.raises(ValueError, match="pinned"):
        validate_route(replace(CONFIG, gemini_model="changed"), route)
    with pytest.raises(ValueError, match="unavailable"):
        validate_route(replace(CONFIG, gemini_api_key=""), route)
    with pytest.raises(ValueError, match="unavailable"):
        resolve_route(ThreadkeepSettings(model_provider="gemini"))


@pytest.mark.parametrize(
    "payload",
    [
        {"primary": "fixture", "use_memory": True},
        {"primary": "gemini", "fallback": "fixture"},
        {"primary": "fixture", "fallback": "gemini"},
        {"primary": "gemini", "fallback": "gemini"},
        {"primary": "other"},
        {"primary": "gemini", "url": "https://invalid.test"},
        {"primary": "gemini", "economy": "false"},
    ],
)
def test_invalid_routes(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        DecisionChoice.model_validate(payload)


def test_disabling_economy_never_silently_upgrades_a_pinned_route() -> None:
    full = replace(CONFIG, model_provider="gemini", enable_deterministic_fast_path=False)
    assert not resolve_route(full).economy
    assert not resolve_route(full, DecisionChoice(primary="mistral-flash")).economy
    low_cost = resolve_route(CONFIG, DecisionChoice(primary="gemini"))
    with pytest.raises(ValueError, match="Economy"):
        validate_route(full, low_cost)
    with pytest.raises(ValueError, match="Economy"):
        resolve_route(full, DecisionChoice(primary="gemini", economy=True))
    validate_route(CONFIG, resolve_route(full))

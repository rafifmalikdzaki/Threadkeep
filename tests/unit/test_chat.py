"""No provider network access. Test a real Pydantic AI run against an in-memory HTTP transport."""

import json
from decimal import Decimal
from typing import Any

import httpx
import pytest

from threadkeep_adapters.chat_model import ChatAdapter, chat_models
from threadkeep_adapters.config import ThreadkeepSettings
from threadkeep_core.chat import ChatContext, Exchange, JobDraft
from threadkeep_runtime.chat import checked_draft, fixture_reply
from threadkeep_worker.workflows import ThreadWorkflow


def test_drafts_use_only_supplied_measurements() -> None:
    context = ChatContext(
        message="Use candidate 0.765 and threshold 0.020.",
        intent="draft",
        history=[
            Exchange(message="Create a job with baseline 0.792 on dataset test-2", answer="Ready.")
        ],
    )
    draft = checked_draft(context, JobDraft(baseline_macro_f1=Decimal("0.999")))
    assert draft.model_dump(mode="json") == {
        "dataset_revision": "test-2",
        "baseline_macro_f1": "0.792",
        "candidate_macro_f1": "0.765",
        "threshold": "0.020",
    }
    empty = ChatContext(message="Compare runs", intent="draft", history=[])
    assert checked_draft(empty, draft) == JobDraft()
    assert fixture_reply(empty).reply.draft == JobDraft()
    runs = [{"role": "baseline"}, {"role": "candidate"}]
    merged = ThreadWorkflow._merge_user_input_into_payload({"runs": runs}, {"macro_f1": "0.765"})
    assert "macro_f1" not in merged["runs"][0]
    assert merged["runs"][1]["macro_f1"] == "0.765"


def test_fixture_does_not_advertise_paid_models_from_keys_alone() -> None:
    cfg = ThreadkeepSettings(gemini_api_key="test", mistral_api_key="test")
    assert list(chat_models(cfg)) == ["fixture"]
    assert (
        "Offline"
        in fixture_reply(ChatContext(message="Hello", intent="chat", history=[])).reply.text
    )


@pytest.mark.unit
async def test_general_chat_uses_one_typed_request_and_user_history(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import openai

    requests = []

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        requests.append(body)
        assert request.url.host == "offline.invalid"
        assert body["model"] == "mistral-5-nano"
        assert "Write a sonnet" in body["messages"][-1]["content"]
        assert "Make it shorter" in body["messages"][-1]["content"]
        # Only the structured final response schema is offered. No executable tools.
        assert len(body["tools"]) == 1
        tool = body["tools"][0]["function"]
        assert set(tool["parameters"]["properties"]) == {"text"}
        assert "macro-F1" not in body["messages"][0]["content"]
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-local",
                "model": body["model"],
                "object": "chat.completion",
                "created": 1,
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "tool_calls",
                        "message": {
                            "role": "assistant",
                            "tool_calls": [
                                {
                                    "id": "final",
                                    "type": "function",
                                    "function": {
                                        "name": tool["name"],
                                        "arguments": json.dumps({"text": "A quiet sky."}),
                                    },
                                }
                            ],
                        },
                    }
                ],
                "usage": {"prompt_tokens": 500, "completion_tokens": 200, "total_tokens": 700},
            },
        )

    original = openai.AsyncOpenAI

    def offline_client(**kwargs: Any) -> openai.AsyncOpenAI:
        assert kwargs["max_retries"] == 0
        return original(
            **kwargs, http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond))
        )

    monkeypatch.setattr(openai, "AsyncOpenAI", offline_client)
    cfg = ThreadkeepSettings(
        enable_live_chat=True, mistral_base_url="https://offline.invalid/v1", mistral_api_key="test"
    )
    adapter = ChatAdapter(cfg, chat_models(cfg)["mistral-nano"])
    result = await adapter.reply(
        ChatContext(
            message="Make it shorter",
            intent="chat",
            history=[Exchange(message="Write a sonnet", answer="A quiet sky, a summer day.")],
        )
    )
    assert result.reply.text == "A quiet sky." and result.reply.draft is None
    assert result.estimated_cost_usd == Decimal("0.000195")
    assert len(requests) == 1


@pytest.mark.unit
@pytest.mark.parametrize("intent", ["chat", "draft"])
async def test_gemini_chat_output_budget_and_usage(monkeypatch, intent):
    from google.genai import models, types

    calls = []

    async def gemini(client, *, model, contents, config, **kwargs):
        conf = types.GenerateContentConfig.model_validate(config)
        calls.append(model)
        assert conf.max_output_tokens == 4096
        assert conf.thinking_config.thinking_level.value == "MINIMAL"
        (fn,) = [fn for t in conf.tools for fn in t.function_declarations]
        args = {"text": "Ready."}
        if intent == "draft":
            args["draft"] = {"threshold": "0.02"}
        assert set(fn.parameters_json_schema["properties"]) == set(args)
        return types.GenerateContentResponse(
            candidates=[
                types.Candidate(
                    content=types.Content(
                        role="model", parts=[types.Part.from_function_call(name=fn.name, args=args)]
                    ),
                    finish_reason="STOP",
                )
            ],
            usage_metadata=types.GenerateContentResponseUsageMetadata(
                prompt_token_count=100,
                candidates_token_count=25,
                thoughts_token_count=10,
                total_token_count=135,
            ),
        )

    monkeypatch.setattr(models.AsyncModels, "generate_content", gemini)
    cfg = ThreadkeepSettings(
        enable_live_chat=True, gemini_api_key="test", gemini_thinking_level="minimal"
    )
    result = await ChatAdapter(cfg, chat_models(cfg)["gemini"]).reply(
        ChatContext(message="Use threshold 0.02", intent=intent, history=[])
    )
    assert calls == [cfg.gemini_model]
    assert result.reply.text == "Ready."
    assert result.reply.draft == (
        JobDraft(threshold=Decimal("0.02")) if intent == "draft" else None
    )
    assert result.input_tokens == 100 and result.output_tokens == 35
    assert result.estimated_cost_usd == Decimal("0.000155")

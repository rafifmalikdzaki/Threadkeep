"""Start the desktop browser test services with a fresh local database and mock inbox."""

from __future__ import annotations

import asyncio
import json
import os
import signal
import subprocess
import sys
import tempfile
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import patch

import psycopg
import uvicorn
from psycopg import sql
from pydantic_ai.exceptions import ModelHTTPError

from threadkeep_adapters.alignment import RecallEvaluation
from threadkeep_adapters.config import ThreadkeepSettings
from threadkeep_adapters.db import to_psycopg_dsn
from threadkeep_adapters.providers import ProviderFaultConfig
from threadkeep_api.app import create_app
from threadkeep_relay.main import serve_relay
from threadkeep_runtime.memory import POLICIES
from threadkeep_worker.main import serve_worker


async def gemini_busy(*args: Any, **kwargs: Any) -> None:
    """Interpose before any Google SDK transport, for a reproducible fallback."""
    raise ModelHTTPError(429, "gemini-3-flash-preview")


async def local_completion(request: dict[str, Any]) -> dict[str, Any]:
    """The test's only provider is a loopback structured-output HTTP fixture."""
    assert (
        request["model"] in {"test-chat-local", "mistral-5-nano", "mistral-5-flash"}
        and len(request["tools"]) == 1
    )
    context = json.loads(request["messages"][-1]["content"])
    assert context.get("evidence") is None
    action = "request_review"
    if request["model"] != "test-chat-local":
        assert context["comparison"]["macro_f1_drop"] == "0.027"
        answer = "Verified regression warrants human review."
        if context["objective"] == "Check the release comparison":
            question = "Which release should the reviewer check?"
            if request["model"] == "mistral-5-nano":
                action = "ask_user"
                answer = question
            else:
                assert context["review_clarification"] == {
                    "question": question,
                    "answer": "Use the December release.",
                }
                assert [m["text"] for m in context["untrusted_memory"]] == [
                    "Use tables in the release comparison."
                ]
    elif context["message"] == "Wait for cancellation":
        await asyncio.sleep(2)
        answer = "This late reply must never appear."
    elif context["history"]:
        assert "notes.txt" in context["history"][-1]["message"]
        assert "print(42)" in context["history"][-1]["answer"]
        answer = "Your earlier example prints **42**."
    else:
        assert "notes.txt" in context["message"] and "forty-two" in context["message"]
        answer = "A Python example\n\n```python\nprint(42)\n```\n\n![Ignored](https://offline.invalid/pixel)"
    return {
        "id": "chatcmpl-fixture",
        "object": "chat.completion",
        "created": 1,
        "model": request["model"],
        "choices": [
            {
                "index": 0,
                "finish_reason": "tool_calls",
                "message": {
                    "role": "assistant",
                    "tool_calls": [
                        {
                            "id": "result",
                            "type": "function",
                            "function": {
                                "name": request["tools"][0]["function"]["name"],
                                "arguments": json.dumps(
                                    {"text": answer}
                                    if request["model"] == "test-chat-local"
                                    else {"action": action, "reason": answer}
                                ),
                            },
                        }
                    ],
                },
            }
        ],
        "usage": {"prompt_tokens": 200, "completion_tokens": 40, "total_tokens": 240},
    }


async def serve(cfg: ThreadkeepSettings) -> None:
    stop = asyncio.Event()
    app = create_app(cfg)
    app.post("/mock/v1/chat/completions")(local_completion)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8000, access_log=False))
    # Only the first post loses its response. The first test checks the
    # resulting receipt without letting a test worker touch a real inbox.
    faults = ProviderFaultConfig(drop_response_after_commit_once=True)
    async with asyncio.TaskGroup() as group:
        group.create_task(serve_worker(cfg, stop_event=stop, faults=faults))
        group.create_task(serve_relay(cfg, stop_event=stop))
        try:
            await server.serve()
        finally:
            stop.set()


def main() -> None:
    # Use the loopback Compose defaults, never inherit credentials, queues or
    # database URLs from a developer's runtime configuration.
    os.environ["PYDANTIC_AI_NO_BANNER"] = "1"
    local = ThreadkeepSettings()
    name = f"desktop_test_{uuid.uuid4().hex}"
    db = sql.Identifier(name)
    with (
        tempfile.TemporaryDirectory(prefix="threadkeep-ui-") as workdir,
        psycopg.connect(to_psycopg_dsn(local.database_admin_url), autocommit=True) as admin,
    ):
        reports = Path(__file__).resolve().parents[1] / "evals/reports"
        evaluation = RecallEvaluation.from_report(
            json.loads((reports / "memory_alignment_v18.json").read_text())
        )
        cfg = replace(
            local,
            memory_evaluation=evaluation,
            memory_policy=POLICIES[
                evaluation.candidate if evaluation.verdict == "eligible" else evaluation.baseline
            ],
            database_admin_url=local.database_admin_url.rsplit("/", 1)[0] + "/" + name,
            database_url=local.database_url.rsplit("/", 1)[0] + "/" + name,
            workflow_task_queue=f"{name}-workflow",
            model_task_queue=f"{name}-model",
            privileged_tools_task_queue=f"{name}-tools",
            artifact_dir=Path(workdir),
            enable_live_chat=True,
            enable_mem0=os.environ.get("THREADKEEP_TEST_MEM0") == "1",
            enable_live_decisions=True,
            gemini_api_key="loopback",
            mistral_api_key="loopback",
            mistral_base_url="http://127.0.0.1:8000/mock/v1",
            model_name="test-chat-local",
            openai_base_url="http://127.0.0.1:8000/mock/v1",
        )
        admin.execute(sql.SQL("CREATE DATABASE {}").format(db))
        try:
            subprocess.run(
                [sys.executable, "-m", "alembic", "upgrade", "head"],
                env={**os.environ, "THREADKEEP_DATABASE_ADMIN_URL": cfg.database_admin_url},
                check=True,
            )

            # Uvicorn handles shutdown and re-raises the signal to its parent
            # handler. Allow the TaskGroup and the database cleanup to finish.
            def on_shutdown(signum: int, frame: object) -> None:
                pass

            for sig in (signal.SIGINT, signal.SIGTERM):
                signal.signal(sig, on_shutdown)
            with patch("google.genai.models.AsyncModels.generate_content", new=gemini_busy):
                asyncio.run(serve(cfg))
        finally:
            admin.execute(sql.SQL("DROP DATABASE {}").format(db))


if __name__ == "__main__":
    main()

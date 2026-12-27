"""Keep SSE shutdown events local to each pytest asyncio loop."""

import pytest
from sse_starlette.sse import AppStatus


@pytest.fixture(autouse=True)
def isolate_sse_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    # sse-starlette stores one asyncio event per process. Each ASGI test gets a fresh loop.
    monkeypatch.setattr(AppStatus, "should_exit_event", None)

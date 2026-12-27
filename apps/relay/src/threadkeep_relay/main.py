"""Threadkeep outbox relay CLI entrypoint."""

from __future__ import annotations

import asyncio
import signal

from temporalio.client import Client

from threadkeep_adapters.config import ThreadkeepSettings
from threadkeep_adapters.db import Database
from threadkeep_adapters.repositories import ThreadkeepRepository
from threadkeep_adapters.telemetry import configure_telemetry
from threadkeep_relay.relay import OutboxRelay


async def serve_relay(
    settings: ThreadkeepSettings | None = None,
    *,
    stop_event: asyncio.Event | None = None,
) -> None:
    cfg = settings or ThreadkeepSettings.from_env()
    configure_telemetry("threadkeep-relay", cfg)

    db = Database(cfg.database_url)
    repo = ThreadkeepRepository(db)
    client = await Client.connect(cfg.temporal_target, namespace=cfg.temporal_namespace)
    relay = OutboxRelay(repo=repo, temporal_client=client, settings=cfg)

    shutdown = stop_event or asyncio.Event()
    if stop_event is None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, shutdown.set)

    try:
        await relay.run_forever(stop_event=shutdown)
    finally:
        await db.close()


def run() -> None:
    asyncio.run(serve_relay())


if __name__ == "__main__":
    run()

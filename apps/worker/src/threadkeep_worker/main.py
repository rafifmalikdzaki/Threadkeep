"""Threadkeep Temporal worker entrypoint hosting split workflow, model, and tool queues."""

from __future__ import annotations

import asyncio
import os
import signal

from temporalio.client import Client
from temporalio.worker import Worker

from threadkeep_adapters.artifacts import LocalArtifactStore
from threadkeep_adapters.config import ThreadkeepSettings
from threadkeep_adapters.conversations import ConversationStore
from threadkeep_adapters.db import Database
from threadkeep_adapters.providers import (
    MockIdempotentInboxProvider,
    MockNonIdempotentInboxProvider,
    ProviderFaultConfig,
)
from threadkeep_adapters.recall import MemoryRecall
from threadkeep_adapters.repositories import ThreadkeepRepository
from threadkeep_adapters.telemetry import configure_telemetry
from threadkeep_worker.activities import ActivityDeps, ThreadkeepActivities
from threadkeep_worker.chat import ChatActivities
from threadkeep_worker.workflows import ModelProbe, ThreadWorkflow


async def serve_worker(
    settings: ThreadkeepSettings | None = None,
    *,
    stop_event: asyncio.Event | None = None,
    faults: ProviderFaultConfig | None = None,
) -> None:
    cfg = settings or ThreadkeepSettings.from_env()
    configure_telemetry("threadkeep-worker", cfg)

    db = Database(cfg.database_url)
    repo = ThreadkeepRepository(db)
    recall = MemoryRecall(repo, cfg)
    artifacts = LocalArtifactStore(cfg.artifact_dir, cfg.artifact_signing_secret)

    drop_once = os.environ.get("THREADKEEP_FAULT_DROP_RESPONSE_ONCE", "").lower() in {"1", "true"}
    effective_faults = faults or ProviderFaultConfig(drop_response_after_commit_once=drop_once)

    deps = ActivityDeps(
        settings=cfg,
        repo=repo,
        recall=recall,
        artifacts=artifacts,
        idempotent_inbox=MockIdempotentInboxProvider(db, faults=effective_faults),
        non_idempotent_inbox=MockNonIdempotentInboxProvider(db, faults=effective_faults),
    )
    acts = ThreadkeepActivities(deps)
    chats = ChatActivities(cfg, repo, ConversationStore(db), artifacts, recall=recall)

    client = await Client.connect(cfg.temporal_target, namespace=cfg.temporal_namespace)

    wf_worker = Worker(
        client,
        task_queue=cfg.workflow_task_queue,
        workflows=[ThreadWorkflow, ModelProbe],
        activities=[
            acts.prepare_experiment_evidence,
            acts.propose_write_and_approval,
            acts.commit_transition,
            acts.consolidate_memory,
            chats.interrupt_chat,
        ],
    )
    model_worker = Worker(
        client,
        task_queue=cfg.model_task_queue,
        activities=[acts.decide_step, chats.reply_to_chat, chats.probe_model],
    )
    tools_worker = Worker(
        client,
        task_queue=cfg.privileged_tools_task_queue,
        activities=[acts.execute_external_write],
    )

    shutdown = stop_event or asyncio.Event()
    if stop_event is None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, shutdown.set)

    try:
        async with wf_worker, model_worker, tools_worker:
            await shutdown.wait()
    finally:
        await recall.close()
        await db.close()


def run() -> None:
    asyncio.run(serve_worker())


if __name__ == "__main__":
    run()

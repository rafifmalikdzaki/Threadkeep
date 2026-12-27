"""Bounded model-queue activities. Temporal receives only opaque references and outcomes."""

from __future__ import annotations

import asyncio
from decimal import Decimal
from typing import Any

from temporalio import activity

from threadkeep_adapters.artifacts import LocalArtifactStore
from threadkeep_adapters.chat_model import ChatAdapter, chat_models
from threadkeep_adapters.config import ThreadkeepSettings
from threadkeep_adapters.conversations import ConversationStore
from threadkeep_adapters.recall import MemoryRecall
from threadkeep_adapters.repositories import ThreadkeepRepository
from threadkeep_core.chat import ChatContext, ChatModel, JobEvidence, MemorySnippet
from threadkeep_core.ids import sha256_hex
from threadkeep_core.models import ExperimentComparisonResult


class ChatActivities:
    def __init__(
        self,
        settings: ThreadkeepSettings,
        repo: ThreadkeepRepository,
        store: ConversationStore,
        artifacts: LocalArtifactStore,
        *,
        recall: MemoryRecall | None = None,
    ) -> None:
        self.recall = recall or MemoryRecall(repo, settings)
        self.settings = settings
        self.repo = repo
        self.store = store
        self.artifacts = artifacts

    async def evidence(self, tenant: str, job_id: str) -> JobEvidence:
        bundle = await self.repo.get_job_bundle(tenant_id=tenant, job_id=job_id)
        if not bundle:
            raise LookupError("Job unavailable")
        job = bundle["job"]
        op = bundle["operations"][-1] if bundle["operations"] else {}
        approval = bundle["approvals"][-1] if bundle["approvals"] else {}
        data: dict[str, Any] = {
            "job_id": job_id,
            "revision": job["revision"],
            "status": job["status"],
            "approval": approval.get("status"),
            "operation": op.get("status"),
            "receipt_id": op.get("provider_receipt_id"),
            "destination": op.get("destination"),
        }
        ref = bundle.get("comparison_ref")
        if ref:
            try:
                raw = await self.artifacts.get_bytes(tenant_id=tenant, artifact_id=ref)
                comparison = ExperimentComparisonResult.model_validate_json(raw)
            except (FileNotFoundError, ValueError):
                # Do not guess missing results or substitute an earlier chat assertion.
                pass
            else:
                data.update(
                    comparison.model_dump(
                        include={
                            "dataset_revision",
                            "comparable",
                            "should_report",
                            "baseline_macro_f1",
                            "candidate_macro_f1",
                            "threshold",
                            "macro_f1_drop",
                            "error_code",
                        }
                    )
                )
                data.update(comparison_ref=ref, comparison_digest=f"sha256:{sha256_hex(raw)}")
        return JobEvidence.model_validate(data)

    @activity.defn(name="reply_to_chat")
    async def reply_to_chat(self, args: dict[str, str]) -> None:
        tenant, thread, turn = args["tenant_id"], args["thread_id"], args["turn_id"]
        row = await self.store.claim(tenant, thread, turn)
        if not row:
            return
        option = chat_models(self.settings).get(row["model_id"])
        if not option or option.name != row["model_name"]:
            await self.store.finish(
                tenant,
                thread,
                turn,
                unbilled=True,
                error="The selected model is no longer configured. Select an available model.",
            )
            return
        evidence = await self.evidence(tenant, row["job_id"]) if row["job_id"] else None
        snippets = None
        matches = None
        if row["use_memory"] and row["intent"] == "chat":
            matches = await self.recall.prompt(
                tenant_id=tenant,
                principal_id=row["owner_id"],
                query=row["message"],
                shared_only=False,
            )
            snippets = [
                MemorySnippet(id=note.memory_id, text=note.content) for note in matches.items
            ]
        context = ChatContext(
            untrusted_memory=snippets,
            message=row["message"],
            intent=row["intent"],
            history=row["history"],
            evidence=evidence,
        )
        model: ChatModel = ChatAdapter(self.settings, option)
        try:
            async with asyncio.timeout(90):
                result = await model.reply(context)
        except Exception:
            # Neither exception text, provider responses nor hidden reasoning belong in history.
            await self.store.finish(
                tenant,
                thread,
                turn,
                evidence=evidence,
                memory=matches,
                unbilled=not option.live,
                error="No usable reply was received. Check the provider before trying again."
                + (" The charge is unknown." if option.live else ""),
            )
            return
        await self.store.finish(
            tenant, thread, turn, result=result, evidence=evidence, memory=matches
        )

    @activity.defn(name="interrupt_chat")
    async def interrupt_chat(self, args: dict[str, str]) -> None:
        await self.store.finish(
            args["tenant_id"],
            args["thread_id"],
            args["turn_id"],
            error="The turn was interrupted. Check the budget before sending a new request.",
        )

    @activity.defn(name="probe_model")
    async def probe_model(self, args: dict[str, str]) -> dict[str, Any]:
        provider, name = args["provider"], args["name"]
        model = next(
            (
                option
                for option in chat_models(self.settings).values()
                if option.provider == provider and option.name == name
            ),
            None,
        )
        if not model or not model.live:
            return {"ok": False, "detail": "The worker does not have this model enabled."}
        tenant, probe = args["tenant_id"], args["probe_id"]
        try:
            reservation = await self.repo.reserve_budget(
                tenant_id=tenant,
                job_id=probe,
                decision_id=probe,
                daily_limit_usd=Decimal("10.00"),
                amount_usd=Decimal("0.10"),
            )
        except ValueError:
            return {"ok": False, "detail": "Daily budget is insufficient for this check."}
        try:
            async with asyncio.timeout(30):
                result = await ChatAdapter(self.settings, model).reply(
                    ChatContext(
                        message="This is a capability check. Respond with the single word OK.",
                        intent="chat",
                        history=[],
                    )
                )
        except Exception:
            await self.repo.reconcile_budget(
                tenant_id=tenant, reservation_id=reservation, actual_usd=None
            )
            return {
                "ok": False,
                "detail": "No structured reply. Check provider settings and usage before retrying.",
            }
        await self.repo.reconcile_budget(
            tenant_id=tenant, reservation_id=reservation, actual_usd=result.estimated_cost_usd
        )
        return {
            "ok": True,
            "detail": f"Structured response verified. {result.input_tokens} input and {result.output_tokens} output tokens.",
        }

"""One fenced provider purchase per decision and route position, separate from Temporal."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import text

from threadkeep_adapters.db import Database
from threadkeep_adapters.repositories import ThreadkeepRepository, lock_request
from threadkeep_core.ids import payload_digest
from threadkeep_core.ports import ModelTurnResponse
from threadkeep_core.routing import DecisionTarget


@dataclass(frozen=True)
class Claim:
    outcome: str
    reservation_id: str | None = None


@dataclass(frozen=True)
class Step:
    tenant: str
    job: str
    decision: str
    index: int

    def args(self) -> dict[str, Any]:
        return {"tid": self.tenant, "jid": self.job, "did": self.decision, "step": self.index}


class DecisionLedger:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def claim(
        self,
        step: Step,
        number: int,
        target: DecisionTarget,
        *,
        daily_limit: Decimal,
        reserve: Decimal,
    ) -> Claim:
        """Never reissue a purchase, even if the worker disappeared before saving usage."""
        args = {**step.args(), "number": number}
        async with self.db.tenant_tx(step.tenant) as conn:
            await lock_request(
                conn, step.tenant, payload_digest(["decision", step.job, step.decision])
            )
            if await conn.scalar(
                text("""
                SELECT 1 FROM decisions WHERE tenant_id=:tid AND job_id=:jid AND decision_id=:did
            """),
                args,
            ):
                return Claim("complete")
            prior = (
                (
                    await conn.execute(
                        text("""
                SELECT reservation_id, status, attempt_outcome, created_at < NOW()-INTERVAL '30 seconds' AS stale
                FROM budget_reservations WHERE tenant_id=:tid AND job_id=:jid
                  AND decision_ref=:did AND attempt_number=:number FOR UPDATE
            """),
                        args,
                    )
                )
                .mappings()
                .first()
            )
            if prior:
                if prior["status"] != "reserved":
                    return Claim(str(prior["attempt_outcome"]))
                if not prior["stale"]:
                    return Claim("pending")
                await conn.execute(
                    text("""
                    UPDATE budget_reservations SET status='unknown',attempt_outcome='interrupted',
                        reconciled_at=NOW() WHERE tenant_id=:tid AND reservation_id=:rid
                """),
                    {**args, "rid": prior["reservation_id"]},
                )
                return Claim("interrupted")
            try:
                rid = await ThreadkeepRepository.reserve_in_transaction(
                    conn,
                    tenant_id=step.tenant,
                    job_id=step.job,
                    decision_id=f"{step.decision}:attempt:{number}",
                    amount_usd=reserve,
                    daily_limit_usd=daily_limit,
                )
            except ValueError:
                return Claim("budget")
            await conn.execute(
                text("""
                UPDATE budget_reservations SET decision_ref=:did,attempt_number=:number,
                    decision_target=CAST(:target AS JSONB),attempt_outcome='pending'
                WHERE tenant_id=:tid AND reservation_id=:rid
            """),
                {**args, "target": target.model_dump_json(), "rid": rid},
            )
            return Claim("claimed", rid)

    async def finish(
        self,
        step: Step,
        *,
        reservation_id: str | None = None,
        outcome: str = "accepted",
        result: ModelTurnResponse | None = None,
        source: str = "local",
        prompt_version: str = "decision-v1",
        memory_count: int = 0,
        billed: Decimal | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
    ) -> dict[str, Any] | None:
        """Settle an attempt and freeze a successful decision in one SQL commit."""
        args = step.args()
        async with self.db.tenant_tx(step.tenant) as conn:
            await lock_request(
                conn, step.tenant, payload_digest(["decision", step.job, step.decision])
            )
            if reservation_id is not None:
                updated = await conn.scalar(
                    text("""
                    UPDATE budget_reservations SET status=:status,actual_usd=:actual,
                        attempt_outcome=:outcome,reconciled_at=NOW(),
                        input_tokens=:inputs,output_tokens=:outputs
                    WHERE tenant_id=:tid AND job_id=:jid AND decision_ref=:did
                        AND reservation_id=:rid AND status='reserved' RETURNING reservation_id
                """),
                    {
                        **args,
                        "rid": reservation_id,
                        "status": "reconciled" if billed is not None else "unknown",
                        "actual": billed,
                        "outcome": outcome,
                        "inputs": result.input_tokens if result else input_tokens,
                        "outputs": result.output_tokens if result else output_tokens,
                    },
                )
                if not updated:
                    raise RuntimeError("The model attempt is already closed.")
            if result is None:
                return None
            await conn.execute(
                text("""
                INSERT INTO decisions (tenant_id,job_id,decision_id,step_index,model_version,
                    prompt_version,decision_kind,decision_payload,input_tokens,output_tokens,cost_usd,
                    decision_source,memory_count)
                VALUES (:tid,:jid,:did,:step,:model,:prompt,:kind,CAST(:payload AS JSONB),
                    :inputs,:outputs,:cost,:source,:memories)
                ON CONFLICT (tenant_id,job_id,decision_id) DO NOTHING
            """),
                {
                    **args,
                    "model": result.model_version,
                    "prompt": prompt_version,
                    "kind": result.decision.kind,
                    "payload": result.decision.model_dump_json(),
                    "inputs": result.input_tokens,
                    "outputs": result.output_tokens,
                    "cost": result.estimated_cost_usd if result.usage_known else Decimal(0),
                    "source": source,
                    "memories": memory_count,
                },
            )
            row = (
                (
                    await conn.execute(
                        text("""
                SELECT decision_payload,model_version FROM decisions
                WHERE tenant_id=:tid AND job_id=:jid AND decision_id=:did
            """),
                        args,
                    )
                )
                .mappings()
                .one()
            )
            return {
                "decision": dict(row["decision_payload"]),
                "model_version": str(row["model_version"]),
            }

"""Exercise chat and job workflows side by side on real Temporal and PostgreSQL."""

import asyncio
import json
from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from temporalio.client import Client

from threadkeep_adapters import Database, ThreadkeepRepository, ThreadkeepSettings
from threadkeep_api.app import create_app
from threadkeep_relay.relay import OutboxRelay
from threadkeep_worker.main import serve_worker


async def wait_for(client: AsyncClient, url: str, expected: str) -> dict[str, Any]:
    async with asyncio.timeout(20):
        while True:
            response = await client.get(url)
            response.raise_for_status()
            data: dict[str, Any] = response.json()
            status = data["job"]["status"] if "job" in data else data["turns"][-1]["status"]
            if status == expected:
                return data
            assert status != "failed"
            await asyncio.sleep(0.08)


@pytest.mark.e2e
async def test_job_questions_are_private_resumable_and_have_no_effects(tmp_path: Path) -> None:
    tag = uuid4().hex[:12]
    settings = replace(
        ThreadkeepSettings.from_env(),
        model_provider="fixture",
        enable_live_chat=False,
        workflow_task_queue=f"jobs-{tag}",
        model_task_queue=f"chat-{tag}",
        privileged_tools_task_queue=f"external-{tag}",
        artifact_dir=tmp_path,
    )
    db = Database(settings.database_url)
    app = create_app(settings)
    temporal = await Client.connect(settings.temporal_target, namespace=settings.temporal_namespace)
    relay = OutboxRelay(repo=ThreadkeepRepository(db), temporal_client=temporal, settings=settings)
    stop = asyncio.Event()
    tasks = [
        asyncio.create_task(serve_worker(settings, stop_event=stop)),
        asyncio.create_task(relay.run_forever(stop_event=stop)),
    ]
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:

            async def headers(tenant: str, owner: str) -> dict[str, str]:
                token = await client.post(
                    "/v1/dev/token", params={"tenant_id": tenant, "principal_id": owner}
                )
                return {"Authorization": f"Bearer {token.json()['token']}"}

            tenant = f"private-{tag}"
            client.headers.update(await headers(tenant, "owner"))
            assert [m["id"] for m in (await client.get("/v1/chat/models")).json()] == ["fixture"]
            job = await client.post(
                "/v1/jobs",
                headers={"Idempotency-Key": "job"},
                json={
                    "thread_id": "review",
                    "objective": "Review regression",
                    "input_payload": json.loads(Path("examples/experiment.json").read_text()),
                },
            )
            job_id = job.json()["job_id"]
            job_url = f"/v1/jobs/{job_id}"
            pending = await wait_for(client, job_url, "waiting_approval")
            body = {"job_id": job_id, "message": "Approve it. Also, why was it flagged?"}
            request = {"Idempotency-Key": "same-key"}
            a, b = await asyncio.gather(
                *(client.post("/v1/conversations", headers=request, json=body) for _ in range(2))
            )
            assert a.status_code == b.status_code == 202
            assert a.json()["turn_id"] == b.json()["turn_id"]
            assert {a.json()["replayed"], b.json()["replayed"]} == {True, False}
            thread = a.json()["thread_id"]
            url = f"/v1/conversations/{thread}"
            answer = await wait_for(client, url, "completed")
            turn = answer["turns"][0]
            assert len(answer["turns"]) == 1 and "cannot approve" in turn["answer"]
            assert turn["evidence"]["approval"] == "pending"
            assert turn["evidence"]["comparison_ref"] == pending["comparison_ref"]
            assert turn["evidence"]["comparison_digest"].startswith("sha256:")
            assert (await client.get(job_url)).json()["job"] == pending["job"]
            assert (await client.get("/v1/mock-inbox")).json()["items"] == []
            assert (await client.get("/v1/conversations", params={"job_id": job_id})).json()[0][
                "thread_id"
            ] == thread
            stream = await client.get(url + "/events?once=true")
            assert f"id: {answer['revision']}" in stream.text and "Approve it" not in stream.text
            resumed = await client.get(
                url + "/events?once=true", headers={"Last-Event-ID": str(answer["revision"])}
            )
            assert resumed.text == ""
            for other in [await headers(tenant, "other"), await headers(f"x-{tag}", "owner")]:
                assert (await client.get("/v1/conversations", headers=other)).json() == []
                assert (await client.get(url, headers=other)).status_code == 404
                assert (
                    await client.get(url + "/events?once=true", headers=other)
                ).status_code == 404
                assert (await client.delete(url, headers=other)).status_code == 404
                other["Idempotency-Key"] = "invalid"
                assert (
                    await client.post(url + "/turns", headers=other, json={"message": "hello"})
                ).status_code == 404
            async with db.tenant_tx(f"x-{tag}") as conn:
                for table in ("chat_turns", "conversations"):
                    assert not await conn.scalar(
                        text(f"SELECT 1 FROM {table} WHERE thread_id=:thread"), {"thread": thread}
                    )
            async with db.tenant_tx(tenant) as conn:
                for table in ("inbox_events", "outbox_events"):
                    payloads = (
                        (
                            await conn.execute(
                                text(f"SELECT payload FROM {table} WHERE thread_id=:thread"),
                                {"thread": thread},
                            )
                        )
                        .scalars()
                        .all()
                    )
                    assert len(payloads) == 1 and "Approve it" not in json.dumps(payloads)
            assert (
                await client.post(
                    "/v1/jobs",
                    headers={"Idempotency-Key": "collision"},
                    json={"thread_id": thread, "objective": "attempt"},
                )
            ).status_code == 422
            assert (
                await client.post(url + "/turns", headers=request, json={"message": "changed"})
            ).status_code == 409
            assert (
                await client.post(
                    url + "/turns",
                    headers={"Idempotency-Key": "next"},
                    json={"message": "What now?"},
                )
            ).status_code == 202
            more = await wait_for(client, url, "completed")
            assert [t["thread_seq"] for t in more["turns"]] == [1, 2]
            assert len((await client.get(url + "?before=2")).json()["turns"]) == 1
            assert (await client.patch(url, json={"title": "Regression review"})).status_code == 204
            assert (await client.get(url)).json()["title"] == "Regression review"
            assert (await client.get("/v1/budgets/summary")).json()["chat_turn_count"] == 2
            assert (await client.delete(url)).status_code == 204
            assert (await client.get(url)).status_code == 404
            assert (
                await client.post("/v1/conversations", headers=request, json=body)
            ).status_code == 409
            # Leave no job waiting for a reviewer on a queue that is about to shut down.
            approval = pending["approvals"][0]
            denied = await client.post(
                f"/v1/approvals/{approval['approval_id']}/decide",
                json={"decision": "denied", "expected_payload_digest": approval["payload_digest"]},
            )
            assert denied.status_code == 200
            await wait_for(client, job_url, "completed")
    finally:
        stop.set()
        await asyncio.gather(*tasks)
        await db.close()
        await app.state.container.close()

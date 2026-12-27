"""Typer and Rich operator CLI communicating strictly through the authenticated Threadkeep API."""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import Any

import httpx
import typer
from rich.console import Console
from rich.table import Table

app = typer.Typer(
    name="threadkeep",
    help="Threadkeep operator CLI: submit, inspect, stream, input, approve, cancel, retry, reconcile, memory, schedules, budget, and outbox.",
    no_args_is_help=True,
)
console = Console()


def _client(api_url: str, token: str) -> httpx.Client:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return httpx.Client(base_url=api_url.rstrip("/"), headers=headers, timeout=30.0)


def _default_api_url() -> str:
    return os.environ.get("THREADKEEP_API_URL", "http://127.0.0.1:8000")


def _default_token() -> str:
    return os.environ.get("THREADKEEP_TOKEN", "")


@app.command()
def submit(
    thread_id: str = typer.Option(..., "--thread", help="Stable thread identifier"),
    objective: str = typer.Option(..., "--objective", help="Job objective"),
    payload_file: Path | None = typer.Option(
        None, "--payload-file", help="JSON input payload file"
    ),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key", help="Idempotency key"),
    api_url: str = typer.Option(_default_api_url(), "--api-url"),
    token: str = typer.Option(_default_token(), "--token", show_default=False),
) -> None:
    """Submit a durable job through the authenticated API."""
    payload: dict[str, Any] = {}
    if payload_file is not None:
        payload = json.loads(payload_file.read_text(encoding="utf-8"))
    ikey = idempotency_key or f"cli-{uuid.uuid4().hex}"
    with _client(api_url, token) as client:
        resp = client.post(
            "/v1/jobs",
            headers={"Idempotency-Key": ikey},
            json={"thread_id": thread_id, "objective": objective, "input_payload": payload},
        )
        resp.raise_for_status()
        console.print_json(data=resp.json())


@app.command()
def jobs(
    limit: int = typer.Option(50, "--limit", min=1, max=200),
    api_url: str = typer.Option(_default_api_url(), "--api-url"),
    token: str = typer.Option(_default_token(), "--token", show_default=False),
) -> None:
    """List tenant jobs with status, thread, revision, and wake condition."""
    with _client(api_url, token) as client:
        resp = client.get("/v1/jobs", params={"limit": limit})
        resp.raise_for_status()
        data = resp.json()

    table = Table(title=f"Jobs ({data.get('count', 0)})")
    table.add_column("Job ID")
    table.add_column("Thread")
    table.add_column("Status")
    table.add_column("Rev")
    table.add_column("Wake Condition")
    for j in data.get("items", []):
        table.add_row(
            str(j["job_id"]),
            str(j["thread_id"]),
            str(j["status"]),
            str(j["revision"]),
            str(j.get("wake_condition") or "—"),
        )
    console.print(table)


@app.command()
def inspect(
    job_id: str = typer.Argument(..., help="Job ID to inspect"),
    as_json: bool = typer.Option(False, "--json", help="Print the job bundle without signed URLs"),
    api_url: str = typer.Option(_default_api_url(), "--api-url"),
    token: str = typer.Option(_default_token(), "--token", show_default=False),
) -> None:
    """Inspect job status, checkpoint, usage, operations, approvals, and timeline."""
    with _client(api_url, token) as client:
        resp = client.get(f"/v1/jobs/{job_id}")
        resp.raise_for_status()
        data = resp.json()

    if as_json:
        data.pop("artifact_links", None)
        typer.echo(json.dumps(data))
        return
    job = data["job"]
    console.print(
        f"[bold]Job:[/bold] {job['job_id']}  [bold]Status:[/bold] {job['status']}  [bold]Rev:[/bold] {job['revision']}"
    )
    if job.get("wake_condition"):
        console.print(f"[bold]Wake Condition:[/bold] {job['wake_condition']}")
    usage = data.get("usage_summary")
    if usage:
        console.print(
            f"[bold]Usage:[/bold] decisions={usage['decision_count']} "
            f"tokens={usage['total_input_tokens']}+{usage['total_output_tokens']} "
            f"cost=${usage['total_cost_usd']}"
        )

    for approval in data.get("approvals", []):
        console.print("Approval", style="bold")
        # Untrusted report text is data, never Rich markup.
        console.print_json(
            data={
                key: approval[key]
                for key in (
                    "approval_id",
                    "status",
                    "destination",
                    "tool_name",
                    "expires_at",
                    "policy_version",
                    "payload_digest",
                    "redacted_preview",
                )
            }
        )
    for operation in data.get("operations", []):
        console.print("Operation", style="bold")
        console.print_json(
            data={
                key: operation[key]
                for key in (
                    "operation_id",
                    "status",
                    "destination",
                    "provider_receipt_id",
                )
            }
        )
    table = Table(title="Timeline")
    table.add_column("Seq")
    table.add_column("Event")
    table.add_column("Summary")
    for ev in data.get("timeline", []):
        table.add_row(str(ev["seq"]), str(ev["event_type"]), str(ev["summary"]))
    console.print(table)


@app.command()
def events(
    job_id: str = typer.Argument(..., help="Job ID to stream via SSE"),
    after_seq: int = typer.Option(0, "--after-seq", help="Resume after sequence ID"),
    once: bool = typer.Option(False, "--once", help="Print currently available events and exit"),
    api_url: str = typer.Option(_default_api_url(), "--api-url"),
    token: str = typer.Option(_default_token(), "--token", show_default=False),
) -> None:
    """Stream resumable SSE timeline events for a job."""
    headers = {"Last-Event-ID": str(after_seq)}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    url = f"{api_url.rstrip('/')}/v1/jobs/{job_id}/events"
    with httpx.stream(
        "GET", url, headers=headers, params={"once": str(once).lower()}, timeout=None
    ) as resp:
        resp.raise_for_status()
        for line in resp.iter_lines():
            if line:
                console.print(line)


@app.command(name="input")
def send_input(
    job_id: str = typer.Argument(..., help="Job ID waiting for user input"),
    message: str = typer.Option(..., "--message", help="Input message"),
    data_json: str = typer.Option("{}", "--data-json", help="Structured JSON fields to merge"),
    api_url: str = typer.Option(_default_api_url(), "--api-url"),
    token: str = typer.Option(_default_token(), "--token", show_default=False),
) -> None:
    """Send authenticated user input to resume a waiting_user job."""
    parsed = json.loads(data_json)
    with _client(api_url, token) as client:
        resp = client.post(
            f"/v1/jobs/{job_id}/input",
            headers={"Idempotency-Key": f"input-{uuid.uuid4().hex}"},
            json={"message": message, "data": parsed},
        )
        resp.raise_for_status()
        console.print_json(data=resp.json())


@app.command()
def retry(
    job_id: str = typer.Argument(..., help="Terminal job ID to retry"),
    reuse_effects: bool = typer.Option(
        True, "--reuse-effects/--no-reuse-effects", help="Reuse confirmed external write receipts"
    ),
    api_url: str = typer.Option(_default_api_url(), "--api-url"),
    token: str = typer.Option(_default_token(), "--token", show_default=False),
) -> None:
    """Create a linked retry job from a terminal job."""
    policy = "reuse_confirmed" if reuse_effects else "none"
    with _client(api_url, token) as client:
        resp = client.post(
            f"/v1/jobs/{job_id}/retry",
            headers={"Idempotency-Key": f"retry-{uuid.uuid4().hex}"},
            json={"effect_reuse_policy": policy},
        )
        resp.raise_for_status()
        console.print_json(data=resp.json())


@app.command()
def approve(
    approval_id: str = typer.Argument(..., help="Approval ID to decide"),
    deny: bool = typer.Option(False, "--deny", help="Deny instead of approve"),
    digest: str | None = typer.Option(None, "--digest", help="Expected canonical payload digest"),
    note: str | None = typer.Option(None, "--note", help="Reviewer note"),
    api_url: str = typer.Option(_default_api_url(), "--api-url"),
    token: str = typer.Option(_default_token(), "--token", show_default=False),
) -> None:
    """Approve or deny a pending external write."""
    decision = "denied" if deny else "approved"
    with _client(api_url, token) as client:
        resp = client.post(
            f"/v1/approvals/{approval_id}/decide",
            json={"decision": decision, "expected_payload_digest": digest, "note": note},
        )
        resp.raise_for_status()
        console.print_json(data=resp.json())


@app.command()
def cancel(
    job_id: str = typer.Argument(..., help="Job ID to cancel"),
    api_url: str = typer.Option(_default_api_url(), "--api-url"),
    token: str = typer.Option(_default_token(), "--token", show_default=False),
) -> None:
    """Request cancellation of a running or waiting job."""
    with _client(api_url, token) as client:
        resp = client.post(
            f"/v1/jobs/{job_id}/cancel",
            headers={"Idempotency-Key": f"cancel-{uuid.uuid4().hex}"},
        )
        resp.raise_for_status()
        console.print_json(data=resp.json())


@app.command()
def inbox(
    destination: str | None = typer.Option(None, "--destination"),
    api_url: str = typer.Option(_default_api_url(), "--api-url"),
    token: str = typer.Option(_default_token(), "--token", show_default=False),
) -> None:
    """Inspect local mock inbox items and receipts."""
    params = {"destination": destination} if destination else {}
    with _client(api_url, token) as client:
        resp = client.get("/v1/mock-inbox", params=params)
        resp.raise_for_status()
        console.print_json(data=resp.json())


@app.command()
def reconcile(
    operation_id: str = typer.Argument(..., help="Operation ID in unknown state"),
    outcome: str = typer.Option("confirmed", "--status", help="confirmed or failed"),
    receipt_id: str | None = typer.Option(None, "--receipt-id"),
    note: str = typer.Option("Manual operator reconciliation", "--note"),
    api_url: str = typer.Option(_default_api_url(), "--api-url"),
    token: str = typer.Option(_default_token(), "--token", show_default=False),
) -> None:
    """Restricted operator reconciliation for operations with unknown remote outcome."""
    with _client(api_url, token) as client:
        resp = client.post(
            f"/v1/operations/{operation_id}/reconcile",
            json={"status": outcome, "provider_receipt_id": receipt_id, "note": note},
        )
        resp.raise_for_status()
        console.print_json(data=resp.json())


@app.command(name="memory-search")
def memory_search(
    query: str = typer.Argument(..., help="Search query"),
    limit: int = typer.Option(10, "--limit", min=1, max=50),
    api_url: str = typer.Option(_default_api_url(), "--api-url"),
    token: str = typer.Option(_default_token(), "--token", show_default=False),
) -> None:
    """Search corroborated tenant memories via FTS or pgvector RRF."""
    with _client(api_url, token) as client:
        resp = client.get("/v1/memory", params={"q": query, "limit": limit})
        resp.raise_for_status()
        console.print_json(data=resp.json())


@app.command(name="memory-add")
def memory_add(
    content: str = typer.Argument(..., help="Semantic fact content"),
    scope: str = typer.Option("private", "--scope", help="private or tenant"),
    kind: str = typer.Option("semantic", "--kind"),
    api_url: str = typer.Option(_default_api_url(), "--api-url"),
    token: str = typer.Option(_default_token(), "--token", show_default=False),
) -> None:
    """Add a corroborated memory entry."""
    with _client(api_url, token) as client:
        resp = client.post(
            "/v1/memory",
            json={"content": content, "scope": scope, "kind": kind, "corroborated": True},
        )
        resp.raise_for_status()
        console.print_json(data=resp.json())


@app.command(name="memory-delete")
def memory_delete(
    memory_id: str = typer.Argument(..., help="Memory ID to erase"),
    api_url: str = typer.Option(_default_api_url(), "--api-url"),
    token: str = typer.Option(_default_token(), "--token", show_default=False),
) -> None:
    """Delete a memory entry and scrub derived FTS/vector content."""
    with _client(api_url, token) as client:
        resp = client.delete(f"/v1/memory/{memory_id}")
        resp.raise_for_status()
        console.print_json(data=resp.json())


@app.command(name="schedules-list")
def schedules_list(
    api_url: str = typer.Option(_default_api_url(), "--api-url"),
    token: str = typer.Option(_default_token(), "--token", show_default=False),
) -> None:
    """List tenant schedules."""
    with _client(api_url, token) as client:
        resp = client.get("/v1/schedules")
        resp.raise_for_status()
        console.print_json(data=resp.json())


@app.command(name="schedules-create")
def schedules_create(
    thread_id: str = typer.Option(..., "--thread"),
    cron: str = typer.Option(..., "--cron"),
    objective: str = typer.Option(..., "--objective"),
    timezone: str = typer.Option("UTC", "--timezone"),
    api_url: str = typer.Option(_default_api_url(), "--api-url"),
    token: str = typer.Option(_default_token(), "--token", show_default=False),
) -> None:
    """Create a durable cron schedule."""
    with _client(api_url, token) as client:
        resp = client.post(
            "/v1/schedules",
            json={
                "thread_id": thread_id,
                "cron_expression": cron,
                "timezone": timezone,
                "objective": objective,
            },
        )
        resp.raise_for_status()
        console.print_json(data=resp.json())


@app.command(name="schedules-delete")
def schedules_delete(
    schedule_id: str = typer.Argument(..., help="Schedule ID to delete"),
    api_url: str = typer.Option(_default_api_url(), "--api-url"),
    token: str = typer.Option(_default_token(), "--token", show_default=False),
) -> None:
    """Delete a durable schedule."""
    with _client(api_url, token) as client:
        resp = client.delete(f"/v1/schedules/{schedule_id}")
        resp.raise_for_status()
        console.print_json(data=resp.json())


@app.command()
def budget(
    api_url: str = typer.Option(_default_api_url(), "--api-url"),
    token: str = typer.Option(_default_token(), "--token", show_default=False),
) -> None:
    """Show daily tenant spend, reservations, unknown holds, and token usage."""
    with _client(api_url, token) as client:
        resp = client.get("/v1/budgets/summary")
        resp.raise_for_status()
        console.print_json(data=resp.json())


@app.command(name="outbox-quarantined")
def outbox_quarantined(
    api_url: str = typer.Option(_default_api_url(), "--api-url"),
    token: str = typer.Option(_default_token(), "--token", show_default=False),
) -> None:
    """List quarantined outbox events awaiting operator inspection."""
    with _client(api_url, token) as client:
        resp = client.get("/v1/outbox/quarantined")
        resp.raise_for_status()
        console.print_json(data=resp.json())


@app.command(name="outbox-redeliver")
def outbox_redeliver(
    outbox_id: int = typer.Argument(..., help="Quarantined outbox ID to redeliver"),
    api_url: str = typer.Option(_default_api_url(), "--api-url"),
    token: str = typer.Option(_default_token(), "--token", show_default=False),
) -> None:
    """Redeliver a quarantined outbox event (audited)."""
    with _client(api_url, token) as client:
        resp = client.post(f"/v1/outbox/{outbox_id}/redeliver")
        resp.raise_for_status()
        console.print_json(data=resp.json())


if __name__ == "__main__":
    app()

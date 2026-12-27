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
    help="Threadkeep operator CLI: submit, inspect, approve, cancel, reconcile, and replay jobs.",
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
    token: str = typer.Option(_default_token(), "--token"),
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
def inspect(
    job_id: str = typer.Argument(..., help="Job ID to inspect"),
    api_url: str = typer.Option(_default_api_url(), "--api-url"),
    token: str = typer.Option(_default_token(), "--token"),
) -> None:
    """Inspect job status, checkpoint, operations, approvals, and timeline."""
    with _client(api_url, token) as client:
        resp = client.get(f"/v1/jobs/{job_id}")
        resp.raise_for_status()
        data = resp.json()

    job = data["job"]
    console.print(
        f"[bold]Job:[/bold] {job['job_id']}  [bold]Status:[/bold] {job['status']}  [bold]Rev:[/bold] {job['revision']}"
    )
    if job.get("wake_condition"):
        console.print(f"[bold]Wake Condition:[/bold] {job['wake_condition']}")

    table = Table(title="Timeline")
    table.add_column("Seq")
    table.add_column("Event")
    table.add_column("Summary")
    for ev in data.get("timeline", []):
        table.add_row(str(ev["seq"]), str(ev["event_type"]), str(ev["summary"]))
    console.print(table)


@app.command()
def approve(
    approval_id: str = typer.Argument(..., help="Approval ID to decide"),
    deny: bool = typer.Option(False, "--deny", help="Deny instead of approve"),
    digest: str | None = typer.Option(None, "--digest", help="Expected canonical payload digest"),
    note: str | None = typer.Option(None, "--note", help="Reviewer note"),
    api_url: str = typer.Option(_default_api_url(), "--api-url"),
    token: str = typer.Option(_default_token(), "--token"),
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
    token: str = typer.Option(_default_token(), "--token"),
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
    token: str = typer.Option(_default_token(), "--token"),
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
    token: str = typer.Option(_default_token(), "--token"),
) -> None:
    """Restricted operator reconciliation for operations with unknown remote outcome."""
    with _client(api_url, token) as client:
        resp = client.post(
            f"/v1/operations/{operation_id}/reconcile",
            json={"status": outcome, "provider_receipt_id": receipt_id, "note": note},
        )
        resp.raise_for_status()
        console.print_json(data=resp.json())


if __name__ == "__main__":
    app()

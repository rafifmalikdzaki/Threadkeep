"""Canonical identifiers, deterministic hashing, and workflow naming."""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any


def new_id(prefix: str) -> str:
    """Generate a prefixed globally unique identifier."""
    return f"{prefix}_{uuid.uuid4().hex}"


def canonical_json_bytes(payload: Any) -> bytes:
    """Serialize a JSON-compatible object deterministically for hashing."""
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        default=str,
    ).encode("utf-8")


def sha256_hex(data: bytes | str) -> str:
    """Return lowercase SHA-256 hex digest."""
    raw = data.encode("utf-8") if isinstance(data, str) else data
    return hashlib.sha256(raw).hexdigest()


def payload_digest(payload: Any) -> str:
    """Compute a deterministic SHA-256 digest of a canonical JSON payload."""
    return f"sha256:{sha256_hex(canonical_json_bytes(payload))}"


def logical_operation_id(
    *,
    tenant_id: str,
    job_id: str,
    intent: str,
    tool_name: str,
    tool_version: str,
    canonical_args: dict[str, Any],
    occurrence_key: str = "primary",
) -> str:
    """Derive a stable logical operation ID independent of attempt count or plan index.

    `occurrence_key` distinguishes intentionally repeated identical actions within one job.
    """
    material = {
        "tenant_id": tenant_id,
        "job_id": job_id,
        "intent": intent,
        "tool_name": tool_name,
        "tool_version": tool_version,
        "args_digest": payload_digest(canonical_args),
        "occurrence_key": occurrence_key,
    }
    return f"op_{sha256_hex(canonical_json_bytes(material))[:32]}"


def workflow_id_for_thread(tenant_id: str, thread_id: str) -> str:
    """Return the single stable Temporal workflow ID for a tenant and thread."""
    return f"thread:{tenant_id}:{thread_id}"

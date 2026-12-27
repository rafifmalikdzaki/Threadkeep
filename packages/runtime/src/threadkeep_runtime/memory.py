"""Pure memory filtering, staleness/supersession checks, and Reciprocal Rank Fusion."""

from __future__ import annotations

from datetime import datetime

from threadkeep_core.models import MemoryRecord


def filter_active_memories(
    records: list[MemoryRecord],
    *,
    tenant_id: str,
    principal_id: str,
    now: datetime,
    include_uncorroborated: bool = False,
) -> list[MemoryRecord]:
    """Filter memories by tenant, access scope, validity interval, expiry, supersession, and corroboration."""
    visible: list[MemoryRecord] = []
    for rec in records:
        if rec.tenant_id != tenant_id:
            continue
        if rec.scope != "tenant" and (
            rec.scope != "private" or rec.owner_principal_id != principal_id
        ):
            continue
        if rec.superseded_by is not None:
            continue
        if rec.valid_from > now:
            continue
        if rec.valid_until is not None and rec.valid_until <= now:
            continue
        if rec.expires_at is not None and rec.expires_at <= now:
            continue
        if not include_uncorroborated and not rec.corroborated:
            continue
        visible.append(rec)
    return visible


def reciprocal_rank_fusion(
    *ranked_lists: list[str],
    k: int = 60,
) -> list[tuple[str, float]]:
    """Combine multiple ranked ID lists via Reciprocal Rank Fusion (RRF)."""
    scores: dict[str, float] = {}
    for ranking in ranked_lists:
        for rank, item_id in enumerate(ranking, start=1):
            scores[item_id] = scores.get(item_id, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))

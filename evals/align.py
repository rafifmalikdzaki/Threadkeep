"""Offline self-improvement with local compare-and-swap activation and rollback."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import signal
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any

from evals.feedback import measure_feedback
from evals.memory_benchmark import run, sandbox
from evals.memory_replay import check_postgres, check_record, paired_changes, replay
from threadkeep_adapters.alignment import (
    DIRECTORY,
    LocalState,
    Selection,
    read_evaluation,
    read_state,
)
from threadkeep_runtime.memory import BASELINE, POLICIES


def _save(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temp = Path(file.name)
        try:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


@contextmanager
def _locked(directory: Path) -> Iterator[None]:
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (directory / "state.lock").open("a+b") as lock:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _transition(directory: Path, expected: LocalState, selection: Selection | None) -> LocalState:
    with _locked(directory):
        state = read_state(directory)
        if expected != state:
            raise RuntimeError(
                "Local recall selection changed during evaluation. Re-run from the current state."
            )
        if selection is not None:
            stack = (*state.selections, selection)
        else:
            if not state.selections:
                raise ValueError("No local promotion to roll back.")
            stack = state.selections[:-1]
        new = LocalState(revision=state.revision + 1, selections=stack)
        _save(directory / "state.json", new.model_dump_json(indent=2).encode() + b"\n")
        return new


def status(state: LocalState) -> dict[str, Any]:
    return {
        "desktop_policy": state.active.name,
        "revision": state.revision,
        "history": [item.model_dump() for item in state.selections],
        "scope": "Local desktop at next startup with Mem0 enabled and no environment override.",
    }


def _persist(report: dict[str, Any], directory: Path) -> str:
    payload = (json.dumps(report, indent=2, sort_keys=True) + "\n").encode()
    digest = hashlib.sha256(payload).hexdigest()
    path = directory / (digest + ".json")
    _save(path, payload)
    return digest


def cycle(
    directory: Path, *, apply: bool = False, semantic: bool = True, workers: int = 1
) -> dict[str, Any]:
    """Never read an input report for promotion. Re-evaluate the complete frozen suite."""
    if apply and not semantic:
        raise ValueError("Activation requires Mem0.")
    before = read_state(directory)
    with sandbox(semantic=semantic) as settings:
        current = before.active if semantic else BASELINE
        report = asyncio.run(run(settings, current, workers=workers))
        if semantic and not report["alignment_failures"]:
            check_record(report, before.active)
        elif not semantic:
            check_postgres(report)
        trial = POLICIES[report["challenger"]] if report["eligible"] else current
        feedback = asyncio.run(measure_feedback(replace(settings, memory_policy=trial)))
        report["feedback"] = feedback
        if not feedback["passed"]:
            report["promotion_blocks"].extend(
                "feedback:" + reason for reason in feedback["gate_failures"]
            )
            report["eligible"] = False
    digest = _persist(report, directory)
    if semantic:
        _save(directory / "latest", (digest + "\n").encode())
    outcome = "evaluated"
    if apply:
        outcome = "rejected"
        if (
            report["eligible"]
            and not report["promotion_blocks"]
            and not report["alignment_failures"]
        ):
            selection = Selection(policy=report["challenger"], report_sha256=digest)
            _transition(directory, before, selection)
            outcome = "activated"
        elif (
            report["challenger"] == report["active"]
            and not report["alignment_failures"]
            and feedback["passed"]
        ):
            outcome = "unchanged"
    return {
        "outcome": outcome,
        "report": str(directory / (digest + ".json")),
        "result": report,
        "state": status(read_state(directory)),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument(
        "--status",
        action="store_true",
        help="Inspect local selection without starting PostgreSQL or Mem0.",
    )
    actions.add_argument(
        "--rollback", action="store_true", help="Restore the previous local selection."
    )
    actions.add_argument(
        "--postgres-only",
        action="store_true",
        help="Exercise SQL retrieval and isolation without tuning.",
    )
    actions.add_argument(
        "--feedback",
        action="store_true",
        help="Measure personalized chat retrieval after reopening Mem0.",
    )
    actions.add_argument(
        "--replay",
        action="store_true",
        help="Verify recorded synthetic rankings without inference or activation.",
    )
    actions.add_argument(
        "--apply",
        action="store_true",
        help="Re-evaluate and activate only after every gate passes.",
    )
    parser.add_argument(
        "--full",
        action="store_true",
        help="Include per-case IDs and the tuning trace on standard output.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        choices=range(1, 5),
        default=1,
        help="One to four isolated local rankers for the main experiment. Defaults to one.",
    )
    args = parser.parse_args()
    if args.workers != 1 and (
        args.feedback or args.replay or args.status or args.rollback or args.postgres_only
    ):
        parser.error("--workers only applies to full Mem0 runs")
    if args.replay:
        output = replay(include_ids=args.full)
    elif args.feedback:
        with sandbox(semantic=True) as settings:
            output = asyncio.run(
                measure_feedback(replace(settings, memory_policy=read_state().active))
            )
        if not args.full:
            del output["cases"]
    elif args.status or args.rollback:
        state = read_state(DIRECTORY)
        if args.rollback:
            state = _transition(DIRECTORY, state, None)
        output = status(state)
        latest = read_evaluation(DIRECTORY)
        output["last_evaluation"] = latest.model_dump() if latest else None
    else:
        output = cycle(
            DIRECTORY, apply=args.apply, semantic=not args.postgres_only, workers=args.workers
        )
        if not args.postgres_only:
            output["holdout_changes"] = paired_changes(
                output["result"]["holdout"]["cases"], include_ids=args.full
            )
        if not args.full:
            result = output["result"]
            del result["tuning_trials"]
            del result["feedback"]["cases"]
            for part in ("tuning", "stress", "holdout", "holdout_stress"):
                if result.get(part):
                    del result[part]["cases"]
    print(json.dumps(output, indent=2))
    result = output.get("result", {})
    if (
        result.get("alignment_failures")
        or result.get("feedback", {}).get("passed") is False
        or output.get("passed") is False
    ):
        return 1
    return 2 if output.get("outcome") == "rejected" else 0


def _terminate(signum: int, _frame: object) -> None:
    # Unwind the ranker, SQL pool and temporary database on a graceful stop.
    raise SystemExit(128 + signum)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, _terminate)
    try:
        sys.exit(main())
    except (ValueError, OSError, RuntimeError) as exc:
        sys.exit(str(exc))

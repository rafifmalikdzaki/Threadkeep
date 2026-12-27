"""Synthetic selection proofs exercise local state independently of measured outcomes."""

import json
from contextlib import nullcontext

import pytest

from evals import align
from evals.memory_replay import REPORT
from threadkeep_adapters.alignment import DIRECTORY, LocalState, Selection, read_state
from threadkeep_adapters.config import ThreadkeepSettings
from threadkeep_runtime.memory import BASELINE


def _proof(name: str) -> Selection:
    digest = align._persist(
        {
            "active": BASELINE.name,
            "challenger": name,
            "eligible": True,
            "backend": "mem0",
            "promotion_blocks": [],
        },
        DIRECTORY,
    )
    return Selection(policy=name, report_sha256=digest)


def test_local_activation_rollback_and_stale_writer(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.delenv("THREADKEEP_MEMORY_POLICY", raising=False)
    monkeypatch.setenv("THREADKEEP_INTERACTIVE_DESKTOP", "true")
    before = read_state()
    assert before == LocalState()
    selection = _proof("guarded-3")
    enabled = align._transition(DIRECTORY, before, selection)
    assert ThreadkeepSettings.from_env().memory_policy.name == selection.policy
    monkeypatch.setenv("THREADKEEP_INTERACTIVE_DESKTOP", "false")
    assert ThreadkeepSettings.from_env().memory_policy == BASELINE
    monkeypatch.setenv("THREADKEEP_MEMORY_POLICY", "semantic-1")
    assert ThreadkeepSettings.from_env().memory_policy.name == "semantic-1"
    monkeypatch.setenv("THREADKEEP_MEMORY_POLICY", "../../invalid")
    with pytest.raises(ValueError, match="THREADKEEP_MEMORY_POLICY"):
        ThreadkeepSettings.from_env()
    with pytest.raises(RuntimeError, match="changed"):
        align._transition(DIRECTORY, before, selection)
    rolled = align._transition(DIRECTORY, enabled, None)
    assert rolled.active == BASELINE and rolled.revision == 2 and read_state() == rolled
    with pytest.raises(RuntimeError, match="changed"):
        align._transition(DIRECTORY, before, selection)
    with pytest.raises(ValueError, match="No local promotion"):
        align._transition(DIRECTORY, rolled, None)


def test_corrupt_report_and_invalid_profile_fail_closed(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("THREADKEEP_INTERACTIVE_DESKTOP", "true")
    monkeypatch.delenv("THREADKEEP_MEMORY_POLICY", raising=False)
    proof = _proof("semantic-3")
    align._transition(DIRECTORY, read_state(), proof)
    (DIRECTORY / (proof.report_sha256 + ".json")).write_text("{}")
    with pytest.raises(ValueError, match="checksum"):
        read_state()
    assert ThreadkeepSettings.from_env().memory_policy == BASELINE
    with pytest.raises(ValueError, match="Unknown memory policy"):
        Selection(policy="custom prompt", report_sha256="0" * 64)
    with pytest.raises(ValueError):
        Selection(policy=BASELINE.name, report_sha256="../invalid")


def test_rejected_result_keeps_state_unchanged(tmp_path, monkeypatch):
    record = json.loads(REPORT.read_text())
    monkeypatch.setattr(align, "sandbox", lambda **_: nullcontext(None))

    async def fresh(*_):
        return record

    monkeypatch.setattr(align, "run", fresh)
    answer = align.cycle(tmp_path, apply=True)
    assert answer["outcome"] == "rejected"
    assert not (tmp_path / "state.json").exists()
    record["eligible"] = True
    record["promotion_blocks"] = []
    with pytest.raises(ValueError, match="promotion_blocks"):
        align.cycle(tmp_path, apply=True)
    with pytest.raises(ValueError, match="requires Mem0"):
        align.cycle(tmp_path, semantic=False, apply=True)
    assert not (tmp_path / "state.json").exists()

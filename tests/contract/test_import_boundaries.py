"""Automated AST import-boundary enforcement across workspace packages and apps."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

FORBIDDEN_IN_CORE = {
    "sqlalchemy",
    "psycopg",
    "alembic",
    "fastapi",
    "uvicorn",
    "temporalio",
    "pydantic_ai",
    "httpx",
    "typer",
    "rich",
    "boto3",
    "opentelemetry",
    "prometheus_client",
    "threadkeep_runtime",
    "threadkeep_adapters",
    "threadkeep_api",
    "threadkeep_worker",
    "threadkeep_relay",
    "threadkeep_cli",
}

FORBIDDEN_IN_RUNTIME = FORBIDDEN_IN_CORE - {"threadkeep_runtime"}

APP_MODULES = {
    "apps/api/src/threadkeep_api": "threadkeep_api",
    "apps/worker/src/threadkeep_worker": "threadkeep_worker",
    "apps/relay/src/threadkeep_relay": "threadkeep_relay",
    "apps/cli/src/threadkeep_cli": "threadkeep_cli",
}


def _collect_top_level_imports(directory: Path) -> list[tuple[Path, str]]:
    found: list[tuple[Path, str]] = []
    for py_file in sorted(directory.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    found.append((py_file, alias.name.split(".")[0]))
            elif isinstance(node, ast.ImportFrom) and node.module:
                found.append((py_file, node.module.split(".")[0]))
    return found


@pytest.mark.contract
def test_core_imports_no_infrastructure() -> None:
    violations = [
        (str(p.relative_to(ROOT)), mod)
        for p, mod in _collect_top_level_imports(ROOT / "packages/core/src/threadkeep_core")
        if mod in FORBIDDEN_IN_CORE
    ]
    assert violations == [], f"Core infrastructure import violations: {violations}"


@pytest.mark.contract
def test_runtime_depends_only_on_core() -> None:
    violations = [
        (str(p.relative_to(ROOT)), mod)
        for p, mod in _collect_top_level_imports(ROOT / "packages/runtime/src/threadkeep_runtime")
        if mod in FORBIDDEN_IN_RUNTIME
    ]
    assert violations == [], f"Runtime import violations: {violations}"


@pytest.mark.contract
def test_apps_never_import_each_other() -> None:
    all_app_names = set(APP_MODULES.values())
    violations: list[tuple[str, str, str]] = []
    for rel_dir, own_pkg in APP_MODULES.items():
        forbidden = all_app_names - {own_pkg}
        for p, mod in _collect_top_level_imports(ROOT / rel_dir):
            if mod in forbidden:
                violations.append((own_pkg, str(p.relative_to(ROOT)), mod))
    assert violations == [], f"Cross-app import violations: {violations}"

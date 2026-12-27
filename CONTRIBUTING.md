# Contributing to Threadkeep

## Prerequisites
- Python `3.13.5` (pinned in `.python-version`)
- `uv` (`>=0.13`)
- Docker & Docker Compose (for PostgreSQL + Temporal integration tests)

## Workflow
1. Sync locked workspace dependencies:
   ```bash
   uv sync --locked --all-packages --all-groups
   ```
2. Make changes respecting package dependency boundaries (`core` <- `runtime` <- `adapters` <- `apps/*`).
3. Run quality gates before committing:
   ```bash
   uv lock --check
   uv run --locked ruff format --check .
   uv run --locked ruff check .
   uv run --locked mypy apps packages
   uv run --locked pytest -q
   ```
4. For dependency changes, always use `uv add --package <member> <pkg>` or `uv remove --package <member> <pkg>` and review the `uv.lock` diff.

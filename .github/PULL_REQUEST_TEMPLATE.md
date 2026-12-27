## Summary
Describe what changed and why.

## Checklist
- [ ] Dependency boundaries preserved (`core` imports zero infrastructure; `apps/*` never import each other)
- [ ] `uv lock --check` and `uv sync --locked --all-packages --all-groups`
- [ ] `uv run --locked ruff format --check .` and `uv run --locked ruff check .`
- [ ] `uv run --locked mypy apps packages`
- [ ] `uv run --locked pytest -q`
- [ ] `./scripts/eval` passes release gates
- [ ] No secrets, `.env`, or local absolute paths committed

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
2. Start local PostgreSQL and Temporal and migrate with `./scripts/dev`. Make changes respecting package dependency boundaries (`core` <- `runtime` <- `adapters` <- `apps/*`).
3. Run quality gates before committing:
   ```bash
   uv lock --check
   uv lock --check --project integrations/mem0
   uv run --locked ruff format --check .
   uv run --locked ruff check .
   uv run --locked mypy apps packages
   uv run --locked pytest -q
   ```
4. For dependency changes, always use `uv add --package <member> <pkg>` or `uv remove --package <member> <pkg>` and review the `uv.lock` diff.

## Desktop checks

Install Bun, Rust and the Tauri 2 development libraries for your platform. With PostgreSQL and Temporal running from `./scripts/dev`, leave ports 8000 and 1420 free. The browser tests start a temporary API, relay, worker, private database, mock provider and Vite preview. To use system Chromium, set `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` to its absolute path and omit the install step.

```bash
cd apps/desktop
bun install --frozen-lockfile
bun run check:format
bun run build
bunx playwright install chromium
bun run test:ui
(cd src-tauri && cargo fmt --check && cargo test --locked)
bun run tauri build --debug --no-bundle
```

To check the [standalone sandbox](docs/architecture/sandbox.md) without starting the backend, run `./scripts/sandbox --port 0` at the repository root. To verify an offline distribution, run `./scripts/sandbox --package /tmp/Threadkeep-Sandbox.zip` with a new file name, extract it, and run `python3 -I -S run.py` in the extracted directory. Try both **Signal smoothing** and **Retry schedules**. The browser suite exercises the same interpreters plus job and chat imports.

The standard suite runs without live model access or local model weights. To also exercise semantic search, run the following from the repository root with PostgreSQL and Temporal available. Setup downloads public model files into ignored storage. The test uses a private test tenant.

```bash
./scripts/setup-mem0
uv run --locked pytest -q integrations/mem0/test_recall.py
(cd apps/desktop && THREADKEEP_TEST_MEM0=1 bun run test:ui)
```

Run `uv run --locked python -m evals.decision_costs --check` to compare the three simulated routes against the saved request counts, prompt sizes and output limits. See [the methodology](docs/architecture/benchmarks.md#decision-traffic).

Use synthetic data for screenshots and issue reports. Keep session tokens, signed URLs, credentials and private transcripts out of logs and commits.

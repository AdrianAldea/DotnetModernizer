# dotnet-modernizer

Migrates legacy .NET Framework and SQL Server code to .NET 10 and PostgreSQL with a LangGraph workflow. A portfolio project: clear code and honest measurements matter more than feature count.

The owner is a senior .NET developer who is new to Python. Explain Python idioms briefly when they differ from C#.

Read `docs/architecture.md` before changing the workflow and `docs/roadmap.md` before starting new work.

## Commands (run in WSL)
- `uv sync`: install
- `docker compose up -d`: start the sandbox database
- `export SANDBOX_DATABASE_URL=postgresql://postgres:postgres@localhost:5433/postgres`
- `uv run modernizer run samples/legacy-orders`: demo, no API key needed
- `uv run pytest`: tests. They skip silently without `dotnet` or the database, so check the skip count
- `uv run ruff check . && uv run ruff format .`: lint and format

## Rules
- Report how a unit was verified. Never call a unit "passed" when its check did not run.
- Use a model only where code cannot decide. Planning and verification are deterministic (ADR 1).
- Reach analysis and execution only through the MCP servers. Never pass API keys to the sandbox.
- Never weaken a check or edit expected behavior to make a migration pass.
- Never run a live model with `--allow-unsafe-execution` unless asked.
- `samples/legacy-orders/replay` contains wrong answers on purpose. Do not fix them.
- Record design decisions in `docs/adr/`, and update the roadmap when an item is done.

## Current state
Phase 1 is done. Next is phase 2: run generated code in a locked-down container, then try a live model.

# dotnet-modernizer

Migrates legacy .NET Framework and SQL Server code to .NET 10 and PostgreSQL with a LangGraph workflow. Clear code and honest measurements matter more than feature count.

The owner is a senior .NET developer who is new to Python. Explain Python idioms briefly when they differ from C#.

Read `docs/architecture.md` before changing the workflow and `docs/roadmap.md` before starting new work.

## Commands (run in WSL)
- `uv sync`: install
- `docker pull mcr.microsoft.com/dotnet/sdk:10.0 && docker pull postgres:16`: get the sandbox images
- `uv run modernizer run samples/legacy-orders`: demo, no API key needed
- `uv run pytest`: tests. They skip silently without Docker or the images, so check the skip count
- `uv run ruff check . && uv run ruff format .`: lint and format

## Rules
- Report how a unit was verified. Never call a unit "passed" when its check did not run.
- Use a model only where code cannot decide. Planning and verification are deterministic (ADR 1).
- Reach analysis and execution only through the MCP servers. Never pass API keys to the sandbox, and never run generated code outside its containers (ADR 4).
- Never weaken a check or edit expected behavior to make a migration pass.
- Never run a live model unless asked.
- The `replay` folders in `samples/` contain wrong answers on purpose. Do not fix them, and do not fix the problems in `samples/edge-cases`.
- Record design decisions in `docs/adr/`, and update the roadmap when an item is done.

## Current state
Phase 1 is done. In phase 2, the container sandbox is done. Next: run a live model on the sample and record tokens, cost and pass rate.

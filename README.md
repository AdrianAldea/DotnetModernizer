# dotnet-modernizer

A multi-agent system that migrates legacy .NET Framework and SQL Server code to .NET 10 and PostgreSQL, and **proves each migrated file as far as it can**: it compiles the C#, compares its output with the legacy code, and runs the SQL on a real database.

Built with Python, LangGraph, MCP and retrieval over migration notes.

## Quick start (WSL or Linux)

You need [uv](https://docs.astral.sh/uv/), the .NET 10 SDK, Docker and `psql` (`sudo apt install postgresql-client`).

```bash
docker compose up -d
export SANDBOX_DATABASE_URL=postgresql://postgres:postgres@localhost:5433/postgres
uv sync
uv run modernizer run samples/legacy-orders
```

It shows the migration plan and waits for your approval. The results go to `out/`; start with `out/report.md`.

This demo needs no API key. It uses recorded answers, two of them wrong on purpose:

| File | Mistake in the recorded answer | How it is caught |
|---|---|---|
| `PricingCalculator.cs` | Rounds midpoints up; ignores case in tier names | Output differs from the legacy code |
| `usp_GetTopOrders.sql` | Ambiguous column, then wrong `NULL` order | Fails when executed on PostgreSQL |

The recorded answers test the pipeline. They say nothing about how well a real model migrates code.

## Use a live model

**A live model's code is executed on your machine.** Use a disposable VM or container with nothing valuable in it.

```bash
uv sync --extra anthropic            # or: azure, ollama
export ANTHROPIC_API_KEY=...
uv run modernizer run samples/legacy-orders --model anthropic:claude-sonnet-5-6 --allow-unsafe-execution
```

## Commands

| Command | Purpose |
|---|---|
| `modernizer run <project>` | Start a run and ask for plan approval |
| `modernizer run <project> --yes` | Approve the plan automatically |
| `modernizer run <project> --max-attempts 1` | Turn reflection off, to measure what it adds |
| `modernizer resume <run-id>` | Continue a paused or crashed run |
| `uv run pytest` | Run the tests |

## Documentation

- [Architecture and pattern map](docs/architecture.md)
- [Roadmap](docs/roadmap.md)
- [Decision log](docs/adr/)

## Layout

```text
src/modernizer/graph.py      LangGraph workflow
src/modernizer/planner.py    dependency ordering
src/modernizer/models.py     recorded and live generators
src/modernizer/knowledge.py  retrieval and learned lessons
src/modernizer/policy.py     guardrails
src/modernizer/servers/      MCP servers: analysis, sandbox
knowledge/                   migration notes used for retrieval
samples/legacy-orders/       legacy app, checks and recorded answers
```

# dotnet-modernizer

[![CI](https://github.com/AdrianAldea/DotnetModernizer/actions/workflows/ci.yml/badge.svg)](https://github.com/AdrianAldea/DotnetModernizer/actions/workflows/ci.yml)

AI can rewrite legacy code quickly, but it is hard to know whether the result still behaves the same. This project migrates .NET Framework and SQL Server code to .NET 10 and PostgreSQL, and **checks every migrated file with a compiler, the legacy code and a real database**. A model writes the code; it never judges its own work.

Built with Python, LangGraph, MCP and retrieval over migration notes.

```mermaid
flowchart LR
    A[Legacy C# and T-SQL] --> P[Plan by dependency]
    P --> H{Human approves}
    H --> G[Generate]
    G --> V{Verify in a<br/>locked-down container}
    V -- fails --> R[Explain the error] --> G
    V -- passes --> O[Migrated file<br/>and evidence]
    V -- out of attempts --> E[Escalate to a human]
```

**What it shows**

- **Evidence, not "passed".** The report says how each file was verified, and says so when behavior was not tested.
- **Tests you keep.** Expected values are recorded from the legacy code and delivered as an xUnit test class next to the migrated file.
- **Feedback from real tools.** Compiler errors, output differences and database errors go back into the next attempt.
- **Safe execution.** Generated code runs in throwaway containers without network, host files or root, and [tests attack them](tests/test_sandbox.py).
- **A person in control.** Nothing is migrated before the plan is approved, and a stopped run can be resumed.

**Status:** the pipeline works end to end on a small sample with recorded answers. It has not been measured with a live model yet; that is the next step on the [roadmap](docs/roadmap.md).

## Quick start (WSL or Linux)

You need [uv](https://docs.astral.sh/uv/) and Docker. The .NET SDK and PostgreSQL run in containers.

```bash
git clone https://github.com/AdrianAldea/DotnetModernizer.git
cd DotnetModernizer
docker build -t modernizer-dotnet sandbox   # .NET SDK plus xUnit
docker pull postgres:16
uv sync
uv run modernizer run samples/legacy-orders
```

It shows the migration plan and waits for your approval. The migration takes about 20 seconds and prints (shortened):

```text
  passed       schema.sql (executed, attempts: 1)
  passed       Models.cs (compiled, attempts: 1)
  attempt 1    usp_GetTopOrders.sql failed: ERROR: column reference "order_id" is ambiguous
  attempt 2    usp_GetTopOrders.sql failed: ERROR: get_top_orders(1) must return {30,20,10} ...
  passed       usp_GetTopOrders.sql (executed, attempts: 3)
  passed       OrderRepository.cs (compiled, attempts: 1)
  attempt 1    PricingCalculator.cs failed: midpoint rounds to even => legacy: "60.12" | migrated: "60.13"
  passed       PricingCalculator.cs (behavior, attempts: 2)
  passed       OrderService.cs (compiled, attempts: 1)

6 of 6 units passed. Report: out/report.md
```

This demo needs no API key. It uses recorded answers, some of them wrong on purpose:

| File | Mistake in the recorded answer | How it is caught |
|---|---|---|
| `PricingCalculator.cs` | Rounds midpoints up; ignores case in tier names | Fails xUnit tests recorded from the legacy code |
| `usp_GetTopOrders.sql` | Ambiguous column, then wrong `NULL` order | Fails when executed on PostgreSQL |

The recorded answers test the pipeline. They say nothing about how well a real model migrates code.

## Use a live model

The model's code runs only in throwaway containers without network, host files or root. See [ADR 4](docs/adr/0004-container-sandbox.md) for the limits of this protection.

```bash
uv sync --extra anthropic            # or: azure, ollama
export ANTHROPIC_API_KEY=...
uv run modernizer run samples/legacy-orders --model anthropic:claude-sonnet-5-6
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
src/modernizer/checks.py     which check a file gets, and its evidence
src/modernizer/characterization.py  xUnit tests from recorded legacy behavior
src/modernizer/policy.py     guardrails
src/modernizer/servers/      MCP servers: analysis, sandbox
sandbox/                     image for the .NET containers
knowledge/                   migration notes used for retrieval
samples/legacy-orders/       legacy app, checks and recorded answers
```

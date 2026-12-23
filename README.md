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
- **Feedback from real tools.** Compiler errors, output differences and database errors go back into the next attempt.
- **Safe execution.** Generated code runs in throwaway containers without network, host files or root, and [tests attack them](tests/test_sandbox.py).
- **A person in control.** Nothing is migrated before the plan is approved, and a stopped run can be resumed.

**Status:** the pipeline works end to end on a small sample with recorded answers. First runs with a local 8B model are [below](#first-measurements); a proper evaluation is still on the [roadmap](docs/roadmap.md).

## Quick start (WSL or Linux)

You need [uv](https://docs.astral.sh/uv/) and Docker. The .NET SDK and PostgreSQL run in containers.

```bash
git clone https://github.com/AdrianAldea/DotnetModernizer.git
cd DotnetModernizer
docker pull mcr.microsoft.com/dotnet/sdk:10.0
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
  attempt 1    PricingCalculator.cs failed: legacy: ... => 60.12 | migrated: ... => 60.13
  passed       PricingCalculator.cs (behavior, attempts: 2)
  passed       OrderService.cs (compiled, attempts: 1)

6 of 6 units passed. Report: out/report.md
```

This demo needs no API key. It uses recorded answers, some of them wrong on purpose:

| File | Mistake in the recorded answer | How it is caught |
|---|---|---|
| `PricingCalculator.cs` | Rounds midpoints up; ignores case in tier names | Output differs from the legacy code |
| `usp_GetTopOrders.sql` | Ambiguous column, then wrong `NULL` order | Fails when executed on PostgreSQL |

The recorded answers test the pipeline. They say nothing about how well a real model migrates code.

## Use a live model

The model's code runs only in throwaway containers without network, host files or root. See [ADR 4](docs/adr/0004-container-sandbox.md) for the limits of this protection.

```bash
uv sync --extra anthropic            # or: azure, ollama
export ANTHROPIC_API_KEY=...
uv run modernizer run samples/legacy-orders --model anthropic:claude-sonnet-5-6
```

### Ollama: a local model, no key and no cost per call

```bash
uv sync --extra ollama
ollama pull qwen2.5-coder:7b
uv run modernizer run samples/legacy-orders --model ollama:qwen2.5-coder:7b
```

- The name after `ollama:` is any model that `ollama list` shows. Pick the largest one that fits in your GPU memory.
- The tool asks for a context of 16,384 tokens, because Ollama's default is often 4,096 and too small for these prompts. Set `OLLAMA_CONTEXT_LENGTH` to change it. A larger context needs more memory.
- **Ollama on Windows, this tool in WSL:** if `curl http://localhost:11434/api/version` fails in WSL, put `networkingMode=mirrored` under `[wsl2]` in `%USERPROFILE%\.wslconfig` and run `wsl --shutdown`, or install Ollama inside WSL. For an Ollama on another address, set `OLLAMA_HOST`.

The report of a live run also lists the model calls, tokens and model seconds.

### First measurements

`qwen3:8b` on Ollama 0.40, Windows 11, AMD RX 7900 XT with 20 GB, up to 3 attempts per file. Lessons from earlier runs were deleted first.

| | Run 1 | Run 2 |
|---|---|---|
| Files passed | 3 of 6 | 4 of 6 |
| Passed on the first attempt | 2 | 2 |
| Input / output tokens | 18,277 / 187,686 | 15,876 / 18,284 |
| Duration | 58.6 min | 6.2 min |

Two runs on one small sample do not measure the model. The durations are not reliable: another program used Ollama at the same time, and answers had no length limit yet, which probably explains the tokens of run 1. `OrderRepository.cs` failed every attempt because of the rule against SQL built from strings, which also blocked `OrderService.cs`.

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
src/modernizer/policy.py     guardrails
src/modernizer/servers/      MCP servers: analysis, sandbox
knowledge/                   migration notes used for retrieval
samples/legacy-orders/       legacy app, checks and recorded answers
```

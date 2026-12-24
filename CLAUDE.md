# dotnet-modernizer

Moves .NET code forward with LangGraph workflows: `upgrade` moves a solution from .NET Framework, .NET Core or .NET to a newer .NET version, `run` rewrites single files and SQL Server scripts. Clear code and honest measurements matter more than feature count.

The owner is a senior .NET developer who is new to Python. Explain Python idioms briefly when they differ from C#.

Read `docs/architecture.md` before changing the workflow and `docs/roadmap.md` before starting new work.

## Commands (run in WSL)
- `uv sync --extra web --extra anthropic --extra ollama`: install
- `docker compose up -d` and `docker pull mcr.microsoft.com/dotnet/sdk:10.0`: prepare the sandbox
- `export SANDBOX_DATABASE_URL=postgresql://postgres:postgres@localhost:5433/postgres`
- `uv run modernizer upgrade samples/net6-warehouse`: upgrade demo, no API key needed. Pull the 6.0 image first
- `docker build --tag modernizer-framework docker/framework`, then `uv run modernizer upgrade samples/net48-invoices`: demo for .NET Framework
- `uv run modernizer run samples/legacy-orders`: rewrite demo, no API key needed
- `uv run modernizer serve samples/net6-warehouse samples/legacy-orders`: web app. Projects can also be loaded in the page, below the home folder or `--root`. Build it first with `npm ci && npm run build` in `web/`
- `uv run pytest tests/test_units.py tests/test_upgrade_units.py tests/test_legacy.py`: fast tests
- `uv run pytest`: all tests, about 35 minutes on two cores. They skip without Docker or the database, so check the skip count
- `uv run modernizer eval`: checks the benchmark, several minutes. Run it after changing a case, a check or the sandbox
- `uv run ruff check . && uv run ruff format .`, and `npm test` in `web/`

## Rules
- The old version decides what is correct in an upgrade. Never compare with what the documentation says.
- A new breaking-change rule needs: a case that triggers it, a case that does not, a note in `knowledge/upgrade/`, and proof from two real SDKs where possible.
- The model must never edit project files, because they can contain commands that run during restore with network. Package names and versions from the model are written by rules, after strict checks.
- Versions are numbers: 0 is .NET Framework, 2.1 is .NET Core 2.1, 10 is .NET 10. Use the functions in `frameworks.py` for names, never your own text.
- Every project that is converted must also build for `net48`. That is how a wrong conversion is noticed.
- Report how a unit was verified. Never call a unit "passed" when its check did not run.
- Use a model only where code cannot decide. Planning and verification are deterministic (ADR 1).
- Reach analysis and execution only through the MCP servers. Never pass API keys to the sandbox.
- Never weaken a check or edit expected behavior to make a migration pass.
- Never run a live model with `--sandbox local` unless asked.
- Never loosen the container options in `servers/sandbox.py`. Add an attack to `tests/test_sandbox.py` for every new protection.
- Errors meant for the user must extend the MCP SDK's `ToolError`. It hides the message of other exceptions.
- The `replay` folders in `samples/` and `evals/cases/` contain wrong answers on purpose. Do not fix them, and do not fix the problems in `samples/edge-cases`.
- Evaluation checks must not explain the trap in their error messages. A model would get the answer for free.
- Do not add notes about the undocumented evaluation traps to `knowledge/`. They measure what the model does alone.
- Never quote results from recorded answers as model quality.
- Record design decisions in `docs/adr/`, and update the roadmap when an item is done.

## Current state
Both workflows, the web app and the benchmark work. Only rewrites were tried with a live model, a local one, before the workflows were combined (see the README). See the open items in `docs/roadmap.md`.

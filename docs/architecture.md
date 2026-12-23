# Architecture

## Flow

```mermaid
flowchart TD
    A[Analyze files in parallel] --> P[Plan by dependency]
    P --> H{Human approves?}
    H -- no --> X[Stop]
    H -- yes --> D[Dispatch ready units]
    D --> M[Migrate units in parallel]
    M --> D
    D -- nothing left --> R[Write report]

    subgraph U [Inside each migrate unit]
        K[Retrieve notes and lessons] --> G[Generate]
        G --> V{Verify}
        V -- failed --> F[Reflect]
        F --> K
        V -- passed --> S[Accept and store lesson]
        V -- out of attempts --> E[Escalate]
    end
```

A **unit** is one legacy file. A unit starts only after everything it depends on was accepted. A `needs_review` unit counts as accepted, so its dependents build on code that no check has run. If a dependency is escalated, its dependents are marked as blocked.

## Verification levels

The report never says just "passed". It states the evidence.

| Level | Meaning |
|---|---|
| `behavior` | Legacy and migrated code gave identical output on the recorded cases |
| `executed` | The SQL ran on PostgreSQL and passed its assertions |
| `compiled` | It compiles. Behavior was not tested |
| `answer` (failures only) | The model gave no usable answer: not the requested JSON, or cut off. This is a failed attempt |
| `not executed` | No check could run, so the unit is marked `needs_review`. This includes SQL whose dependency failed to run |

## Pattern map

| Pattern | Where | Problem it solves |
|---|---|---|
| Plan-and-execute | `planner.py`, `dispatch` | Files must be migrated in dependency order |
| Orchestrator-workers | `dispatch` and the `migrate` subgraph | Independent files can run at the same time |
| Parallel fan-out | `Send("analyze", ...)` | Analysis of one file does not need the others |
| Evaluator-optimizer | `generate` and `verify`, `checks.py` | A compiler and a database judge better than a second model |
| Reflection | `reflect` | A raw error often hides the root cause |
| RAG | `knowledge.py`, `knowledge/` | Models forget migration traps such as `NULL` ordering |
| Long-term memory | `lessons.jsonl`; recorded runs use their own file | A verified fix should help the next file |
| Tool use over MCP | `tools.py`, `servers/` | Tools run in separate processes with separate rights |
| Human-in-the-loop | `approve` with `interrupt` | A person owns the plan |
| Durable execution | SQLite checkpointer | Runs can pause for days or survive a crash |
| Guardrails | `policy.py` | Rejects known-bad code before it runs |

## Security

- Generated code runs only in throwaway containers without network, host files, root or capabilities, and with CPU, memory, process, time and output limits ([ADR 4](adr/0004-container-sandbox.md)). `tests/test_sandbox.py` attacks it.
- The sandbox server gets an environment allowlist, and containers get no host variables, so generated code never sees model API keys. A test checks this.
- The analysis server receives text only. It has no file or network tools.
- Models choose no file names. Targets come from `modernizer.json`.
- Source code is untrusted: comments may contain prompt injection. The prompt treats it as data, and every result must still pass verification.
- `policy.py` is a filter that can be bypassed. It gives early, clear feedback; the container is the boundary. Containers share the host kernel, so use a VM if you need protection from kernel exploits.

## Known limits

- Dependencies are matched by name, not by real symbol resolution. A property that shares a type's name creates an extra dependency, and possibly a false cycle.
- Units run in waves. The next wave starts when every unit of the current one is done, so one slow unit delays the rest.
- One file maps to one file. The tool does not split or merge files, and file names must be unique.
- Only top-level `*.cs` and `*.sql` files are read. `.csproj`, `web.config`, Razor and WebForms are not handled.
- Candidates can use only the base class library, because the sandbox cannot download NuGet packages.
- Behavior checks need legacy code that compiles on .NET 10, which means pure logic without `System.Web`.
- `OrderRepository` is compiled but not run against PostgreSQL yet.

# Architecture

Two workflows share the same tools, checkpoints, sandbox and web app. [Upgrade](#upgrade-workflow) moves a whole solution to a newer .NET version. [Rewrite](#rewrite-workflow) turns legacy files into modern ones.

## Parts

| Part | Job |
|---|---|
| `runs.py` | Starts and continues runs, for the command line and the web app |
| `upgrade/graph.py` | The upgrade workflow: its steps and their order |
| `upgrade/assessment.py` | The first step: reads the solution and makes the plan |
| `upgrade/scan.py` | Finds code that is known to behave differently, with the Roslyn analyzer |
| `upgrade/rules.py` | Changes that need no judgement: project files, packages, Docker, pipelines |
| `upgrade/legacy.py`, `upgrade/classic.py` | Plan for .NET Framework solutions, and conversion of old project files |
| `upgrade/frameworks.py` | What the tool knows about versions, and which SDK runs them |
| `upgrade/compare.py` | Decides what is wrong after an upgrade |
| `upgrade/edges.py`, `upgrade/probe/` | Calls the methods that the model changed with edge cases, in both versions |
| `upgrade/clashes.py` | Solves clashes between own extension methods and new ones in .NET, without a model |
| `upgrade/repair.py` | Collects what the model gets to see, and checks its package changes |
| `upgrade/fixer.py` | The recorded and the live model for fixes, and the check of every edit |
| `upgrade/conversation.py` | What a person writes to the model after an upgrade, and what it answers |
| `upgrade/workspace.py` | Private copy of the solution, patch, encodings and line endings |
| `graph.py`, `planner.py`, `project.py` | The rewrite workflow, its order and its input |
| `characterization.py` | Writes the harness of a behavior check from a list of inputs |
| `models.py` | Recorded and live models, including local ones with Ollama |
| `knowledge.py`, `knowledge/` | Retrieval over notes and learned lessons |
| `policy.py` | Guardrails for what is sent out and what comes back |
| `servers/analysis.py`, `servers/analyzer/` | MCP server with a Roslyn analyzer written in C# |
| `servers/sandbox.py`, `servers/solution.py` | MCP server that builds and runs code |
| `servers/dotnet.py` | Container isolation, used by both servers |
| `web.py`, `web/` | FastAPI backend and React frontend |
| `live.py` | The runs that the web app has started, and how it shows them |
| `model_choice.py` | The AI model for new runs of the web app, and which ones the page may choose |
| `catalog.py` | The projects that the web app offers, and the folders it may show |
| `evals.py`, `evals/` | Benchmark for rewrites |

## Upgrade workflow

```mermaid
flowchart TD
    A[Assess: versions, packages, known breaking changes] --> H{Human approves?}
    H -- no --> X[Stop]
    H -- yes --> B[Run the old version twice]
    B -- does not build --> X2[Report and stop]
    B --> U[Update project files by rules]
    U --> V[Build and run the new version, compare]
    V -- problems --> F[Model proposes a fix]
    F --> G{Allowed?}
    G -- no --> F
    G -- yes --> V
    V -- same tests and output after a fix --> E[Call the changed methods with edge cases, in both versions]
    E -- other results --> F
    E -- same results or no attempts left --> R
    V -- no problems or no attempts left --> R[Scan again, write patch and report]
```

- **The old version is the specification.** Its test results, program output and HTTP responses are recorded before anything changes. It runs twice, so that values which change every time, such as timestamps, are not compared. The version number of .NET itself is ignored too.
- **Known breaking changes** come from Roslyn rules in `BreakingChanges.cs`. They cover changes that still compile, because the compiler reports the others. Notes in `knowledge/upgrade/` explain each one, with the version that introduced it.
- **Name clashes need no model.** If .NET has an extension method with the same name as one of the solution now, code turns the call into a static call of the own method ([ADR 23](adr/0023-solve-name-clashes-without-a-model.md)).
- **A fix must improve the result.** If a change makes it worse, it is undone, and the model sees its edits together with what they caused. Building counts most, then the number of differences, then obsolete APIs.
- **One bad edit does not cost the good ones.** If only some of the changed files do not compile, the change is tried once more without them ([ADR 17](adr/0017-keep-the-part-of-a-fix-that-builds.md)).
- **Edge cases of changed methods are compared too.** Tests and output show only some values. So every method that the model changed is called with up to 400 made-up arguments, on the old and the new version. The model gets two extra attempts for the differences ([ADR 20](adr/0020-edge-cases-for-changed-methods.md)).
- **A person can write to the model afterwards**, in the web app. It answers, or tries up to three more times from the current files. Every change passes the same checks ([ADR 24](adr/0024-write-to-the-model-after-an-upgrade.md)).
- **The model works with limits.** It can read files, replace exact text in source files and choose an existing version of a package that is already used. It cannot change project files, hide warnings, or touch tests that compile.

### .NET Framework

```mermaid
flowchart LR
    O[Old project file] --> C[Converted once]
    C --> A["SDK style for net48"] --> M[Built with the .NET SDK, run on Mono]
    C --> N["SDK style for net10.0"] --> D[Built and run on .NET 10]
    M --> V[Compare]
    D --> V
```

- **Both versions have the same format.** The converted project is written twice, for `net48` and for the target. Whatever differs in the comparison therefore comes from .NET, not from the conversion. If the converted project does not build for `net48`, the conversion is wrong or something is missing.
- **The upgrade continues without a baseline.** Some old solutions only build on Windows. Then the report says that behavior was not compared, and why.
- **Projects that cannot move stay.** ASP.NET applications, Office add-ins and Workflow projects keep their files. Everything they refer to targets both versions.

### What the evidence means

| Report says | Meaning |
|---|---|
| Behaves like the old version in *n* tests and *m* output lines | Exactly these were compared, and they are equal |
| So did *n* changed methods in *m* edge cases | The methods that the model changed gave the same results for made-up arguments. "Not compared" names the methods that could not be called |
| Changed methods gave other results in edge cases | Tests and output are equal, but the listed calls are not. Decide whether such values can occur |
| Behavior was NOT compared | It builds. There were no tests or checks |
| Behaves differently | It builds, but the listed differences remain |
| Check these places yourself | Known breaking changes that are still in the code |

### Limits of upgrades

- Only C# is analyzed and fixed. SDK-style project files of F# and Visual Basic are updated, old-style ones are not converted.
- Programs run on Linux without network. Windows desktop projects can be compiled if their packages allow it, but not run. Tests that need a database, a service or Windows fail before the upgrade too, and are then left out.
- **Mono is not .NET Framework.** These differences are known: characters without a place in a code page become `?` instead of a similar letter, `Encoding.Default` is UTF-8, hash codes of texts differ, and `Math.Round` of a constant such as `2.5` rounds up. Registry, WMI and other parts of Windows are missing. Recorded output from Windows avoids all of this.
- .NET Core 1.x, 2.0, 2.2 and 3.0 run on the next version that has an image. What changed between the two is not compared. The scan still reports it.
- `project.json`, web site projects without a project file, and COM references are not converted.
- Git for Windows can give new files Windows line endings when you apply `upgrade.patch`, because its setting `core.autocrlf` is usually on.
- Programs run with the culture en-US. A narrow space (U+202F) before AM and PM counts as a normal space, because it comes from the language data of the system.
- Edge cases are only tried for methods that the model changed, one call at a time. Methods that are generic or need a type such as `HttpClient` are left out. A private method can differ without anybody noticing it from outside. After an upgrade from .NET Framework, a difference can also come from Mono.
- NuGet feeds that need a login do not work yet.
- Tests on Microsoft.Testing.Platform, which TUnit and new xUnit projects can use, write no TRX file. They count as "not compared".
- Packages that do not follow the .NET version stay as they are. The model may change them only when they cause an error.
- The solution must fit into 3 GB of memory while it is built.
- The list of breaking changes is a selection, not complete.

## Rewrite workflow

```mermaid
flowchart TD
    A[Analyze files in parallel] --> P[Plan by dependency]
    P --> H{Human approves?}
    H -- no --> X[Stop]
    H -- yes --> D[Dispatch ready units]
    D --> M[Migrate units in parallel]
    M --> D
    D -- nothing left --> I[Integrate: check all files together]
    I --> R[Write solution, tests and report]

    subgraph U [Inside each migrate unit]
        K[Retrieve notes and lessons] --> G[Generate]
        G --> V{Verify}
        V -- failed --> F[Reflect]
        F --> K
        V -- passed --> S[Accept and store lesson]
        V -- out of attempts --> E[Escalate]
    end
```

A **unit** is one legacy file, or several files that depend on each other and cannot be compiled separately. A unit starts only after everything it depends on was accepted. If a dependency is escalated, its dependents are marked as blocked.

### Verification levels

The report never says just "passed". It states the evidence.

| Level | Meaning |
|---|---|
| `behavior` | Legacy and migrated code gave identical output on the recorded cases |
| `executed` | The SQL ran on PostgreSQL and passed its assertions |
| `applied` | PostgreSQL accepts the SQL. Its results were not tested |
| `compiled` | It compiles. Behavior was not tested |
| `answer` (failures only) | The model gave no usable answer: not the requested JSON, or cut off. This is a failed attempt |
| `not executed` | No database was available, so the unit is marked `needs_review` |

### Behavior checks

A person lists inputs, and the legacy code supplies the expected values. A cases file, such as `samples/legacy-orders/checks/pricing-cases.json`, holds one C# expression to call and, per case, the C# expressions for its variables. Then:

1. **Generate.** `characterization.py` writes a small C# program that prints the result of every case, or the type of the exception.
2. **Record.** It runs twice on the legacy code. If the two outputs differ, the legacy answers prove nothing, and the run stops with an explanation.
3. **Compare.** The same program runs on the migrated code, in a container that never sees the expected values.
4. **Keep.** Accepted files are written with xUnit tests that expect the recorded output.

For more than one call per case, name your own C# file as `harness` in `modernizer.json`. The cases in `evals/cases/` show how. See [ADR 14](adr/0014-generate-the-harness-from-inputs.md).

## Pattern map

| Pattern | Where | Problem it solves |
|---|---|---|
| Specification by example | `compare.py`, `compare_behavior` | Old systems have no written specification, but they can be run |
| Agentic retrieval | `fix` in `upgrade/graph.py` | The model asks for the files it needs instead of getting the whole solution |
| Rollback | `is_better` | A bad change must not become the start of the next attempt |
| Plan-and-execute | `planner.py`, `dispatch` | Files must be migrated in dependency order |
| Orchestrator-workers | `dispatch` and the `migrate` subgraph | Independent files can run at the same time |
| Parallel fan-out | `fan_out_analysis` | SQL scripts and C# are analyzed at the same time |
| Evaluator-optimizer | `generate` and `verify` | A compiler and a database judge better than a second model |
| Reflection | `reflect` | A raw error often hides the root cause |
| RAG | `knowledge.py`, `knowledge/` | Models forget migration traps such as `NULL` ordering |
| Long-term memory | `lessons.jsonl`; recorded runs use their own file | A verified fix should help the next file |
| Tool use over MCP | `tools.py`, `servers/` | Tools run in separate processes with separate rights |
| Human-in-the-loop | `approve` with `interrupt` | A person owns the plan |
| Durable execution | SQLite checkpointer | Runs can pause for days or survive a crash |
| Guardrails | `policy.py` | Rejects known-bad code before it runs, hides passwords before source is sent out |
| Retry with backoff | `RetryPolicy` in `graph.py` | A rate limit should not use up a migration attempt |
| Evaluation | `evals.py` | Shows whether notes and reflection are worth their cost |
| Final gate | `integrate` | Two files can pass alone and still clash with each other |

## Security

Generated code is treated as hostile. `tests/test_sandbox.py` attacks each of these protections.

| Threat | Protection |
|---|---|
| Sending data out | Containers have no network |
| Reading host files | No project or home folder is mounted. Files are streamed in |
| Leaking source through NuGet | Packages are restored in a separate container that has network but gets only project files |
| Poisoning the package cache | Containers that run code can only read it |
| Changing the build | The model cannot edit project files, which can contain commands |
| Taking over the host | Non-root user, no capabilities, no new privileges, read-only system |
| Using up the machine | Limits on memory, CPU, processes, time and output size |
| Stealing keys | The MCP servers get an environment allowlist without model API keys |
| Hostile SQL | A temporary role without admin rights, in a temporary database |
| Prompt injection in legacy code | Source is passed as data, and every result must still pass verification |

The web app listens on localhost only, checks the `Host` header, and refuses requests from other web sites. The page can load projects, but only from folders below one root, which is the home folder or `--root` ([ADR 15](adr/0015-load-projects-in-the-web-app.md)). It can choose a model that is stored in Ollama ([ADR 16](adr/0016-choose-a-local-model-in-the-web-app.md)). It cannot choose any other model, or the sandbox.

What remains:

- A container shares the host kernel. For code from strangers, use a VM or gVisor.
- Restoring packages runs MSBuild on the solution's own project files, with network. Do not upgrade solutions that you do not trust.
- The two MCP servers are trusted and can control Docker.
- Generated SQL can connect to other databases on the same server, so keep that server disposable.
- The web app has no login. Do not expose it to a network. On a computer with several users, choose a small `--root`.
- `--sandbox local` has none of the container protections.

## Limits of rewrites

- `.csproj`, `web.config`, Razor and WebForms are not migrated.
- NuGet packages are not available in the sandbox. Code that needs them does not compile there, unless you build your own image and set `SANDBOX_IMAGE`.
- Behavior checks need legacy code that compiles on .NET 10, which means pure logic without `System.Web`.
- Files that depend on each other are merged into one migrated file. Large groups may exceed what a model can return.
- A generated harness sees the returned value or the type of the exception. It does not see changed arguments, console output or exception messages.
- T-SQL is analyzed with patterns, not a parser, so dynamic SQL hides dependencies.
- `OrderRepository` in the sample is compiled but not run against PostgreSQL. That needs Npgsql in the sandbox image.
- If two dependencies clash, the file that uses both is blamed first. The integration step then names the real conflict.

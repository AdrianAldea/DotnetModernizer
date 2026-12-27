# dotnet-modernizer

[![CI](https://github.com/AdrianAldea/DotnetModernizer/actions/workflows/ci.yml/badge.svg)](https://github.com/AdrianAldea/DotnetModernizer/actions/workflows/ci.yml)

Moves .NET code forward and **proves that it still behaves the same**. AI writes the changes. Compilers, tests and side-by-side runs of the old and new version decide what is accepted.

| | Upgrade | Rewrite |
|---|---|---|
| For | A whole solution: .NET Framework 4.x, .NET Core or .NET 5 to 10 | Single files from .NET Framework and SQL Server |
| Result | .NET 8, 9, 10 or 11 | .NET 10 and PostgreSQL |
| Command | `modernizer upgrade` | `modernizer run` |

Built with Python, LangGraph, MCP, Roslyn, FastAPI and React.

![Overview of a finished upgrade from .NET 6 to .NET 10](docs/images/upgrade.png)

## Why comparing matters

The sample is a small .NET 6 solution. After changing the target framework to .NET 10, it needs one fix to compile. Then **four of its five results are different, without any warning**:

| Code | .NET 6 | .NET 10 |
|---|---|---|
| `(int)9_500_000_000.0` | Negative number | Largest `int` |
| `ids.Contains(x.Id)` in an expression | Works | `ArgumentException` |
| `BinaryFormatter` | Works | Always throws |
| `SpecialFolder.Personal` on Linux | Home folder | Documents folder |

The tool finds these places in advance with Roslyn, measures the difference, and lets the AI fix them.

The older the version, the more of these there are. All of the following compile, and all are measured on real SDKs:

| Code | Old result | New result | Changed in |
|---|---|---|---|
| `2.675.ToString("F2")` | `2.68` | `2.67` | .NET Core 3.0 |
| `Encoding.GetEncoding(1252)` | Works | Throws | .NET, unlike .NET Framework |
| `action.BeginInvoke(…)` on a delegate | Works | Throws | .NET, unlike .NET Framework |
| `app.UseMvc()` | Works | Throws at startup | ASP.NET Core 3.0 |
| `(decimal)0.1234567890123456789` from a `double` | `0.123456789012346` | `0.1234567890123456773698862321` | .NET 11 |

## Supported versions

| From | To | How the old version is run |
|---|---|---|
| .NET Framework 4.x | 8, 9, 10, 11 | On Mono, see [.NET Framework](#net-framework) |
| .NET Core 1.0, 1.1, 2.0 | 8, 9, 10, 11 | On .NET Core 2.1, because Microsoft has no image for them |
| .NET Core 2.1, 3.1 | 8, 9, 10, 11 | On its own SDK |
| .NET Core 2.2, 3.0 | 8, 9, 10, 11 | On .NET Core 3.1, because Microsoft has no image for them |
| .NET 5, 6, 7, 8, 9, 10 | Every later version from 8 to 11 | On its own SDK |

The tool goes to the target in one step. Notes and rules for all versions in between are applied.

## Quick start (WSL or Linux)

You need [uv](https://docs.astral.sh/uv/), Docker, git and Node 22. The .NET SDKs run in containers.

```bash
git clone https://github.com/AdrianAldea/DotnetModernizer.git
cd DotnetModernizer
docker pull mcr.microsoft.com/dotnet/sdk:6.0
docker pull mcr.microsoft.com/dotnet/sdk:10.0
uv sync --extra web
(cd web && npm ci && npm run build)
uv run modernizer serve samples/net6-warehouse
```

Open <http://localhost:8000>. To work on another solution, use **Load a project** on that page: paste the path of its folder, or browse to it. The page can only load folders below your home folder. For others, start it with `--root`, for example `uv run modernizer serve --root /mnt/c/code`.

When an upgrade by a live model has ended, you can **write to the AI** on its page, for example "Startup.cs still accepts numbers as text. Fix it in another way." It answers, or tries again from the current files, and every change is built and compared like before.

For the terminal, use `uv run modernizer upgrade samples/net6-warehouse`; it needs neither Node nor the `web` extra.

The demo needs no API key. It plays back recorded AI answers. One of them is wrong on purpose: it replaces the obsolete password API with a stronger algorithm. That compiles, but every stored password would stop working. The comparison catches it.

## Upgrade your own solution

```bash
uv sync --extra web --extra anthropic            # or: azure, ollama (see below)
export ANTHROPIC_API_KEY=...
uv run modernizer upgrade ~/code/shop --to 10 --model anthropic:claude-sonnet-5-6
```

1. It copies the solution and shows a plan. Your folder is only read.
2. After your approval, it builds the old version and runs it twice, to learn what it does.
3. It updates target frameworks, `global.json`, packages that follow the .NET version, Dockerfiles and pipelines. This part uses no AI.
4. It builds the new version and compares it. The AI fixes what broke, up to five times.
5. It writes `out/<run-id>/` with a report, the upgraded solution and `upgrade.patch`.

The model can also run on your own PC, see [local models](#local-models-with-ollama). Without `--model`, it does everything except the fixes and reports the open problems. That is often enough for a small upgrade.

### What is compared

| What | How |
|---|---|
| Unit tests | Found automatically. Every test that passed before must pass again |
| Web apps | Started automatically and asked for `/`. Name more requests in `upgrade.json` |
| Command line programs | Run without arguments automatically. For more, `--check "src/Shop.Cli report --month 5"` or `upgrade.json` |

```json
{
  "solution": "Shop.sln",
  "checks": [
    { "project": "src/Shop.Cli", "args": ["report"] },
    { "project": "src/Shop.Api", "requests": [
      { "path": "/products" },
      { "method": "POST", "path": "/orders", "body": { "productId": 1 } }
    ] }
  ]
}
```

`samples/net6-bookings` has unit tests and no recorded answers. .NET 8 changes nothing there. On .NET 10, one test fails, and the report names it.

**Methods that the AI changed are also called with edge cases**, such as zero, NaN, empty texts and very large numbers, on the old and the new version. Tests and output miss some mistakes that this finds. The model gets two extra attempts to correct them. The report shows each call that still has another result. Whether such a value can occur in your program is for you to decide.

**If nothing can be compared, the report says that the result only compiles.** Programs run without network, so checks that need a database or another service cannot work.

### .NET Framework

.NET Framework runs only on Windows. To compare anyway, the old version runs on [Mono](https://www.mono-project.com/) in a container. Build that image once, then try the sample:

```bash
docker build --tag modernizer-framework docker/framework
uv run modernizer upgrade samples/net48-invoices
```

What happens to the projects:

- Old project files become short SDK-style files. `packages.config` moves into the project file. Files that were never compiled stay excluded.
- Parts of .NET Framework that are packages now, such as `System.Configuration`, are added as packages.
- **ASP.NET applications (System.Web) stay on .NET Framework**, because they must be ported to ASP.NET Core by hand. The libraries they use then target both versions, so you can move step by step.
- Windows Forms and WPF projects are converted for `net10.0-windows`. They can be compiled, but not run and compared.
- What has no successor, such as Remoting or MSMQ, is listed with file and line before you approve the plan.

Mono is close to .NET Framework but not the same, see the [limits](docs/architecture.md#limits-of-upgrades). For full certainty, run the old program on Windows, save its output to a file in the solution, and name it in `upgrade.json`:

```json
{ "checks": [{ "project": "src/Shop.Cli", "args": ["report"], "expected": "recorded/report.txt" }] }
```

### Good to know

- Pull the image of each version you use: `docker pull mcr.microsoft.com/dotnet/sdk:8.0`. The tool tells you which ones are missing.
- .NET 8 and 9 are out of support since 10 November 2026. They still work as targets, with a warning.
- `.modernizer/` keeps a copy of each upgraded solution, so that a run can continue later. Delete it when you no longer need it.
- A live model receives parts of your source code. Check that you may share it. Passwords in connection strings are hidden first, but other secrets are not detected.
- Read the [known limits](docs/architecture.md#limits-of-upgrades).

## Rewrite legacy files

For SQL Server scripts, and for code that needs a new design instead of an upgrade:

```bash
docker compose up -d
export SANDBOX_DATABASE_URL=postgresql://postgres:postgres@localhost:5433/postgres
uv run modernizer run samples/legacy-orders
```

Two more samples work the same way: `samples/legacy-payroll` has other traps, and [`samples/edge-cases`](samples/edge-cases/README.md) shows how the tool reacts to problems.

Each file is rewritten, compiled and compared with the output of the legacy code. You only list the [inputs](docs/architecture.md#behavior-checks); the expected values come from the legacy code, and you get them as xUnit tests. SQL runs on a real PostgreSQL. `modernizer init <folder>` prepares your own project. See the [architecture](docs/architecture.md) for details and limits.

`modernizer eval` measures how well a model handles 24 small rewrites with known traps. See [evals](evals/README.md).

## Local models with Ollama

A local model needs no key, costs nothing per call, and your code stays on your PC.

```bash
uv sync --extra web --extra ollama
ollama pull qwen2.5-coder:7b
uv run modernizer run samples/legacy-orders --model ollama:qwen2.5-coder:7b
```

- In the web app, choose the model under **AI model**. It is used for new runs, also after a restart. Only models that are stored in your Ollama are offered; for a hosted model, start `serve` with `--model`.
- The name after `ollama:` is any model that `ollama list` shows. Pick the largest one that fits in your GPU memory. `upgrade` and `eval` accept it too.
- The tool asks for a context of 16,384 tokens, because Ollama's default is often 4,096 and too small for these prompts. Set `OLLAMA_CONTEXT_LENGTH` to change it. A larger context needs more memory. Upgrades send more code than rewrites, so they may need it.
- Some models think before they answer. If the thoughts use up the length limit of an answer, the tool asks once more without thinking. The report counts both calls.
- **Ollama on Windows, this tool in WSL:** if `curl http://localhost:11434/api/version` fails in WSL, put `networkingMode=mirrored` under `[wsl2]` in `%USERPROFILE%\.wslconfig` and run `wsl --shutdown`, or install Ollama inside WSL. For an Ollama on another address, set `OLLAMA_HOST`.

The report of a live run also lists the model calls, tokens and model seconds.

## How well it works

- **Upgrades without AI:** tested on [73 real sample projects](docs/real-projects.md). 63 could be built in the test environment. All 63 were upgraded to .NET 10, and 46 of them were compared, with identical output.
- **.NET Framework:** 450 old project files from Microsoft's samples were converted. [363 of the 442 that could be tried](docs/real-projects.md#net-framework-projects) build again, and the other 79 need parts of Windows that the test environment did not have. One real library, ServiceStack.Text from 2016, was moved from .NET Framework 4.0 to .NET 10 with a two-line fix. The comparison found that its JSON changes.
- **Breaking changes:** the notes that guide the model are [tested](tests/test_claims.py) on .NET Core 2.1 and 3.1, .NET 5 to 11, and Mono.
- **AI fixes in upgrades: three small projects with two local models**, from .NET 6 to .NET 10, with up to five attempts:

| Project | `qwen3:8b` | `devstral:24b` |
|---|---|---|
| `samples/net6-bookings` | same output in 2 of 3 runs, 2 attempts, 2.8 min | same output, 1 attempt, 34 s |
| `samples/net6-warehouse` | same output, 5 attempts, 1.5 min | same output, one obsolete call left, 5 attempts, 1.6 min |
| LibraryDesk, a console program that is not in this repository | same output, 4 attempts, 2.5 min | same output, 5 attempts, 1.6 min |

  These are single runs of commit `0272a8a`, except `net6-bookings` with `qwen3:8b`. "Same output" includes test results. The times are model time (Ollama 0.40, AMD RX 7900 XT with 20 GB). Temperature 0 makes most repeats identical, but not all: the three runs of `net6-bookings` with `qwen3:8b` had the same settings, and one failed. The workflow was improved while looking at these projects, and all three were made to contain known breaking changes, so expect less on your own code. Equal output is also not proof: in `net6-bookings`, `qwen3:8b` returned -1 where .NET 6 gave the smallest integer, and no test noticed. Review every change.

  The runs in the table were made before the tool compared [edge cases of changed methods](docs/adr/0020-edge-cases-for-changed-methods.md). `qwen3:8b` was run again with it. At first (commit `c524fac`), the check found the -1 and similar mistakes, but the model did not correct them. Now the model also sees the original file and gets two extra attempts for edge cases (commit `9fc92ec`):

| `qwen3:8b` with edge cases | Commit | Output and tests | Edge cases that differ |
|---|---|---|---|
| `samples/net6-bookings`, run 1 | `c524fac` | same | 27 of 241 calls, at first 62 |
| `samples/net6-bookings`, run 2 | `c524fac` | different | |
| `samples/net6-bookings`, runs 3 and 5 | `9fc92ec` | same | none, at first 62 |
| `samples/net6-bookings`, run 4 | `9fc92ec` | different | |
| `samples/net6-warehouse`, run 1 | `c524fac` | same | 2 methods, for NaN and similar values (26 and 11 of 241 calls) |
| `samples/net6-warehouse`, runs 2 and 3 | `9fc92ec` | same | 1 method, for NaN and Infinity (26 of 241 calls) |
| `samples/net6-warehouse`, run 4 | `98c5d3b` | does not build | |
| `samples/net6-warehouse`, run 5 | `98c5d3b` | same | 1 of 241 calls, for `null` |

  Runs 3 and 5 of `net6-bookings` made the same edits, so they count as one result. They needed five attempts and no extra one. Runs 2 and 3 of `net6-warehouse` used the two extra attempts without success: the model did not know the name of the JSON option that allows NaN. A note in `knowledge/` names it since then. That solved NaN and Infinity in run 5, but in run 4 the model declared a variable twice and could not correct it, because its edits matched two places. The tool now names the lines of both places. This has not been measured. The note was written after looking at this sample, so expect less on your own code.

  A fourth project, a small web API on .NET Core 3.1 that is not in this repository, was upgraded to .NET 10 with `devstral:24b`. The first run did not build after five attempts, because the tool kept fixes that only traded one error for another. After that was corrected (commit `92c0bc4`), two runs gave the same patch: same results in 10 tests and 5 responses, and in 421 edge cases, with all five attempts. The project was made to contain known breaking changes, and two of its findings were added after looking at it.

- **AI rewrites: two samples with two local models**, with up to three attempts per file (commit `4edfd5a`):

| Files passed | `qwen3:8b` | `devstral:24b` |
|---|---|---|
| `samples/legacy-payroll`, before [ADR 21](docs/adr/0021-ask-again-for-repeated-code.md) | 3 of 6, twice | 1 of 6, twice |
| `samples/legacy-payroll` | 3 of 6, twice | 5 of 6, twice |
| `samples/legacy-orders` | 4 of 6 | 5 of 6 |

  A run took 10 to 17 minutes with `qwen3:8b` and 3 to 4 minutes with `devstral:24b`, while a game used the same graphics card (Ollama 0.40, AMD RX 7900 XT with 20 GB). Every file that failed was rejected and named in the report. "Passed" does not always mean that behavior was compared: for some files, compiling was the only check. The tool was improved while looking at the payroll sample, and these are only a few runs, so expect less on your own code.

- **Which model? `devstral:24b`.** It was compared with its successor `devstral-small-2:24b`, one run per sample (rewrites with commit `8333620`, upgrades with `92c0bc4`):

| Sample | `devstral:24b` | `devstral-small-2:24b` |
|---|---|---|
| `samples/legacy-payroll` | 5 of 6 files passed | 5 of 6 files passed |
| `samples/legacy-orders` | 6 of 6 passed, but one is wrong | 6 of 6 passed, but one is wrong |
| `samples/net6-bookings` | same output, 4 attempts | same output, 1 attempt |
| `samples/net6-warehouse` | same output, 1 edge case differs, one obsolete call left, 7 attempts | does not build, 5 attempts |
| The web API described above | same output, 5 attempts, twice | same output, 3 attempts |

  The wrong files were found by reading the code. `devstral:24b` left out orders without a total; the check of the sample now notices that. `devstral-small-2` passed a total as text, which PostgreSQL refuses, in a file that is only compiled. Both models failed at the same SQL procedure, which needs whole numbers instead of decimals. In `net6-warehouse`, `devstral-small-2` sent the same edit five times, and the tool did not notice, because it did not compare fixes that also ask for a package. That was corrected and has not been measured. With so few runs, small differences mean little.

  `qwen3.8:27b` was left out. It fits in 20 GB of graphics memory, but an answer took 2 to 6 minutes while a game used the same card, and no run was completed.

## Commands

| Command | Purpose |
|---|---|
| `modernizer upgrade <folder> --to 10` | Upgrade a solution |
| `modernizer run <folder>` | Rewrite legacy files |
| `modernizer init <folder>` | Prepare a folder for `run` |
| `modernizer serve [<folder>...]` | Open the web app. `--root` sets where the page may load projects from |
| `modernizer resume <run-id>` | Continue a paused or crashed run |
| `modernizer eval` | Measure a model on rewrites |
| `uv run pytest`, `npm test` in `web/` | Run the tests. They skip what Docker or the database cannot support |

## Documentation

- [Architecture, pattern map, security and limits](docs/architecture.md)
- [Test on 73 real projects](docs/real-projects.md)
- [Evaluation](evals/README.md)
- [Roadmap](docs/roadmap.md)
- [Decision log](docs/adr/)

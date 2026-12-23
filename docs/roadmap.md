# Roadmap

Each phase ends with something you can demonstrate.

## Phase 1: core loop (done)
LangGraph workflow, two MCP servers, retrieval, reflection, approval, checkpoints, report, tests and CI.

## Phase 2: safe live runs
- [x] Run builds, harnesses and SQL in a container without network, as a non-root user, with CPU and memory limits
- [ ] Run a live model on the sample and record tokens, cost and pass rate. First two runs with `qwen3:8b` are in the README; repeat them with the answer limit
- [ ] Generate xUnit characterization tests instead of the hand-written harness

**Done when** a live run needs no `--allow-unsafe-execution` flag.

## Phase 3: Roslyn MCP server in C#
- [ ] Replace name matching with real symbol resolution
- [ ] Load `.sln` and `.csproj` files, NuGet references and `web.config`
- [ ] Swap it in behind the existing `analyze_csharp` tool contract

**Done when** an open-source .NET Framework solution gets a correct plan.

## Phase 4: evaluation and better retrieval
- [ ] A set of 20 to 30 migration cases with known traps
- [ ] Compare: no RAG, RAG, RAG with reflection. Publish the table in the README
- [ ] PostgreSQL with pgvector, hybrid search and reranking, kept only if the numbers improve
- [ ] Run the evaluation in CI and fail on regressions

**Done when** you can say what each pattern adds, in percent.

## Phase 5: product
- [ ] FastAPI backend and a React screen for plan approval and diffs
- [ ] One pull request per accepted unit
- [ ] OpenTelemetry traces, and LangSmith or Langfuse
- [ ] Deploy to Azure Container Apps with Managed Identity and Bicep
- [ ] A reviewer agent for readability, measured against human reviews

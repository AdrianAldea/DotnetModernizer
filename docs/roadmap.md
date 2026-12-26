# Roadmap

Each phase ends with something you can demonstrate.

## Phase 1: core loop (done)
LangGraph workflow, two MCP servers, retrieval, reflection, approval, checkpoints, report, tests and CI.

## Phase 2: safe live runs (one item left)
- [x] Containers without network, as a non-root user, with resource limits
- [x] SQL as a restricted role in a temporary database
- [x] xUnit characterization tests from the recorded legacy output, and a list of inputs instead of a hand-written harness
- [x] Tokens, API retries, hidden connection string passwords
- [x] Local models with Ollama, so a live run needs no key
- [x] Choose a local model in the web app
- [ ] Run a live model on the sample and publish the pass rate. Runs with `qwen3:8b` and `devstral:24b` on both samples are in the README. Open: newer models, and more runs

## Phase 3: version upgrades (done, except live results)
- [x] .NET Framework 4.x, .NET Core 1.0 to 3.1 and .NET 5 to 10 as source, .NET 8 to 11 as target
- [x] Old project files become SDK style, checked by building them for .NET Framework again
- [x] Run the old and new version side by side: tests, program output, HTTP responses
- [x] Roslyn rules and notes for breaking changes that still compile
- [x] Package updates, Dockerfiles, GitHub and Azure pipelines, patch for git
- [x] Upgrade a sample without recorded answers with a live model: `samples/net6-bookings`, see the README
- [x] Notice fixes that are already in the file, and steer the model to the open problem
- [x] Solve clashes between own extension methods and new ones in .NET without a model
- [x] Compare edge cases of the methods that the model changed, because tests and output miss some mistakes
- [ ] Repeat the comparison of the local models with the check of edge cases. Done for `qwen3:8b` on two projects, open for `devstral:24b`
- [ ] Upgrade a real solution with a live model and publish the result
- [ ] Benchmark with recorded and live results, like the one for rewrites
- [ ] Private NuGet feeds
- [ ] Old-style Visual Basic projects
- [ ] Help with ASP.NET MVC and Web API: move controllers to ASP.NET Core
- [ ] Run the old version on Windows instead of Mono, for solutions that need it
- [ ] Tests on Microsoft.Testing.Platform
- [ ] More breaking changes for ASP.NET Core and EF Core, found in the code instead of only in notes. Done for numbers written as text in JSON requests and for dates in addresses

## Phase 4: rewrites of real codebases (partly done)
- [x] Roslyn analyzer in C# with real symbol resolution
- [x] Files that depend on each other, subfolders, old text encodings, `init`
- [ ] Keep SQL Server as an option
- [ ] NuGet packages in the sandbox for rewrites
- [ ] Parse T-SQL with Microsoft's ScriptDom

## Phase 5: evaluation (one item left)
- [x] 24 rewrite cases with known traps, each proven with a wrong and a correct answer
- [x] Comparison with and without notes, with one attempt and several
- [ ] Publish results for at least two models. Needs an API key

## Phase 6: product (partly done)
- [x] Web app to approve plans, follow progress and review changes
- [x] Load projects in the web app
- [x] Write to the AI after an upgrade, so that it answers or tries another way
- [ ] The same for rewrites
- [ ] Open a pull request with the patch
- [ ] OpenTelemetry traces
- [ ] Azure Container Apps with Managed Identity and Bicep, once there is a login

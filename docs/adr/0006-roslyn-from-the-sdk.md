# 6. Analyze C# with the Roslyn that ships in the SDK

**Status:** accepted. Replaces the first analyzer, which matched names.

**Context.** Matching names created false dependencies: a property called `Customer` looked like the type `Customer`. It also missed real ones, such as extension methods.

**Decision.** A small C# program uses Roslyn's semantic model. It references the compiler assemblies inside the .NET SDK, so it needs no NuGet and builds in the same container without network. The Python MCP server starts it once per project.

**Consequences.** Dependencies are real symbols, and some risks can be found precisely, such as an integer division that is converted to `decimal`. Types from missing assemblies like `System.Web` stay unresolved, which is enough here. Analysis takes about ten seconds, because the program is built each time.

# 2. Put analysis and execution behind MCP servers

**Status:** accepted

**Context.** Generated code must not share a process or secrets with the orchestrator. The C# analyzer should later be written in C# with Roslyn.

**Decision.** Two stdio MCP servers, using the official Python SDK v2, which supports the 2026-07-28 specification. The graph calls them directly. The model does not choose tools, because the steps are fixed.

**Consequences.** Each server gets only the environment it needs, and a server can be rewritten in another language without changing the graph. Every call has serialization overhead, which is small next to a build.

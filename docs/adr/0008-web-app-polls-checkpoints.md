# 8. Keep web app state in the checkpoints

**Status:** accepted

**Context.** Runs take minutes and may outlive the server process.

**Decision.** LangGraph checkpoints are the only lasting state. The server keeps just the live step of each file in memory. The browser asks for the run once per second while it is active, instead of holding a stream open.

**Consequences.** After a crash the app shows the run as paused, and "Continue run" picks it up. Polling is simple and enough for a local tool with one user. Only one run can be active at a time.

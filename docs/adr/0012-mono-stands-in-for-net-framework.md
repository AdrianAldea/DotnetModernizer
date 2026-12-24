# 12. Mono stands in for .NET Framework

**Status:** accepted

**Context.** The old version is the specification, so it must run. .NET Framework runs only on Windows. Windows containers need Docker to be switched to another mode, in which the containers for modern .NET do not run. Running old programs directly on the user's computer would give up the isolation.

**Decision.** The converted project is built for `net48` with the modern SDK and Microsoft's reference assemblies, and run on Mono in the same isolated container. Output that a person recorded on Windows can replace that of Mono for each check.

**Consequences.** One Docker setup is enough, and number formatting, delegates, code pages and app domains behave like .NET Framework. Mono differs in some details, which are listed in the architecture document. The report always says that Mono was used. Programs that need Windows cannot be compared without recorded output.

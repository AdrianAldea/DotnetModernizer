# 4. Run generated code in throwaway containers

**Status:** accepted

**Context.** Generated C# ran as the current user with network access. Generated SQL was as risky: `psql` ran on the host, and a line such as `SELECT 1 \! command` passed the policy filter and started a shell.

**Decision.** Every sandbox call starts a new container and removes it afterwards. It has no network, no capabilities, a read-only root file system, a non-root user, and limits on CPU, memory, processes, time and output. Files travel over stdin, so no host folder is mounted. SQL gets its own PostgreSQL inside such a container. It runs as a role that is not a superuser, and `\restrict` turns off psql's own commands. There is no option to run outside a container.

**Consequences.** Live models no longer need `--allow-unsafe-execution`, so the flag is gone. Docker is required, but the .NET SDK, `psql` and a separate database are not. Each check pays for container startup, and packages cannot be restored without network, so candidates may use only the base class library. If Docker or an image is missing, the run stops instead of blaming the candidate. Containers share the host kernel, so this does not stop a kernel exploit.

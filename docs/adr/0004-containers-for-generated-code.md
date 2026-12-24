# 4. Run generated code in containers without mounts

**Status:** accepted

**Context.** Verification needs to execute code that a model wrote. A process on the host can read files, use the network and act as the user.

**Decision.** Each build and program gets a new container with no network, no privileges and hard limits. Files are streamed in as a tar archive instead of being mounted. SQL goes through a driver rather than `psql`, as a temporary role, because `psql` can run shell commands on the host.

**Consequences.** Live models no longer need an "unsafe" flag, and users do not need the .NET SDK. A demo run is slower: about 58 seconds instead of 25 on a two-core machine. NuGet packages must be part of the image, because containers cannot download them.

# 11. Restore packages and run code in separate containers

**Status:** accepted

**Context.** Real solutions need NuGet, so something needs network access. Code changed by a model must not have it.

**Decision.** The first container has network and gets only project files. It fills a package cache. The second container gets the source code, has no network, and can only read the cache.

**Consequences.** Source code cannot leave through a build. The second container must switch off NuGet's security audit, because SDKs since .NET 8 contact NuGet for it. Private feeds with a login are not supported yet.

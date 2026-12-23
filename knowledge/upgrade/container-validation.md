since: 9

# Dependency injection checks with HostBuilder
An app that uses `new HostBuilder()` directly now checks all registrations at startup in the Development environment, as Host.CreateDefaultBuilder and WebApplication always did. A missing service or a singleton that uses a scoped service then stops the start. Fix the registration: the error was there before, but hidden.

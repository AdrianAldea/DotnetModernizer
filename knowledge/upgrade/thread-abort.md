since: 1.0

# Thread.Abort (SYSLIB0006)
Thread.Abort, Suspend and Resume throw PlatformNotSupportedException in .NET. Pass a CancellationToken to the work and check it, or use Thread.Interrupt to end a wait. Work that cannot be cancelled needs its own process.

since: 1.0

# Parts of .NET that only work on Windows
The registry, Windows services, performance counters, the event log, WMI, DirectoryServices and System.Drawing.Common are packages now and throw PlatformNotSupportedException on Linux and macOS. The compiler warns with CA1416. Check OperatingSystem.IsWindows() before the call, or give the project the target framework with -windows.

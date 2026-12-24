since: 1.0

# Application domains
AppDomain.CreateDomain compiles, but throws PlatformNotSupportedException in .NET. Use AssemblyLoadContext with isCollectible: true to load and unload plug-ins, and a separate process for isolation. AppDomain.CurrentDomain still works.

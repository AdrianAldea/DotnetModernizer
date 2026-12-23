since: 1.0

# DbProviderFactories.GetFactory
.NET Framework registers providers in machine.config. .NET has no such file, so GetFactory("System.Data.SqlClient") throws ArgumentException. Register the provider once at the start: `DbProviderFactories.RegisterFactory("System.Data.SqlClient", SqlClientFactory.Instance)`.

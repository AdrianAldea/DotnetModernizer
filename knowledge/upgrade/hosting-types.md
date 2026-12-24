since: 3.0

# Renamed hosting types in ASP.NET Core 3.0
IHostingEnvironment is IWebHostEnvironment (Microsoft.AspNetCore.Hosting) or IHostEnvironment (Microsoft.Extensions.Hosting). IApplicationLifetime is IHostApplicationLifetime. EnvironmentName is Environments. The constructor of Startup can only receive IConfiguration, IWebHostEnvironment and IHostEnvironment. With the old WebHost builder other services still work there.

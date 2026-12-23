since: 10

# WebHostBuilder, IWebHost and WebHost (ASPDEPR004, ASPDEPR008)
These types are obsolete. Use Host.CreateDefaultBuilder(args).ConfigureWebHostDefaults(...) with the existing Startup class, which is the smallest change, or WebApplication.CreateBuilder(args). IHost replaces IWebHost.

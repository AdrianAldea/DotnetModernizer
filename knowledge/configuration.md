# ConfigurationManager and app settings
ConfigurationManager.AppSettings and ConnectionStrings do not read appsettings.json. Bind settings to a typed options object once at startup and inject it. Parse decimals with InvariantCulture: legacy code that used the server culture can read 1.500 as 1500 on a Romanian or German server.

since: 1.0

# ConfigurationManager and app.config
ConfigurationManager needs the package System.Configuration.ConfigurationManager and reads <program>.dll.config, which the build creates from app.config. Sections with a handler from System.Web or System.ServiceModel are not read. In a web application there is no web.config for settings: they come from appsettings.json through IConfiguration.

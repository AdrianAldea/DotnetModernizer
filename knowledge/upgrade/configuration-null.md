since: 10

# Null values in configuration
A null in appsettings.json used to be read as an empty string and is preserved as null since .NET 10. Code that expects an empty string can throw NullReferenceException. Use ?? "" or make the option nullable.

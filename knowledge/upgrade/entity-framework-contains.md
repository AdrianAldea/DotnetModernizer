since: 8

# EF Core 8: Contains with a list
Contains on a list is sent to SQL Server as one JSON parameter and uses OPENJSON, which needs database compatibility level 130 or higher. For an older database call UseSqlServer(connection, options => options.UseCompatibilityLevel(120)).

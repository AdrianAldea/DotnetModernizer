since: 1.0

# Entity Framework 6
EntityFramework 6.3 and later run on .NET, with System.Data.SqlClient. There is no designer for .edmx files, but existing generated code works. .NET does not read the <entityFramework> section of the old web.config: use a class derived from DbConfiguration. Moving to EF Core is a separate project, because queries can behave differently.

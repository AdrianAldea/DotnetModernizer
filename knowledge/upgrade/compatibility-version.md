since: 11

# SetCompatibilityVersion in ASP.NET Core
CompatibilityVersion and SetCompatibilityVersion have had no effect since ASP.NET Core 3.0, and .NET 11 removes them. Delete the call. AddMvc() keeps working without it.

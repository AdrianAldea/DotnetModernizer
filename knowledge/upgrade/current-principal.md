since: 1.0

# Thread.CurrentPrincipal
In .NET Framework this is never null: without a login it is an unauthenticated GenericPrincipal. In .NET it is null until it is set, so `Thread.CurrentPrincipal.Identity` throws NullReferenceException. ASP.NET Core does not set it either: use HttpContext.User.

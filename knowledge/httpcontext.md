# HttpContext.Current and System.Web
HttpContext.Current does not exist in ASP.NET Core. Domain and service classes should depend on a small ICurrentUser interface. The web host implements it with IHttpContextAccessor.

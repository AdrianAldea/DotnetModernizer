since: 1.0

# System.Web, HttpContext.Current and web forms
System.Web is not part of .NET, apart from HttpUtility. In a class library, pass the needed values as parameters instead of reading HttpContext.Current. In ASP.NET Core, IHttpContextAccessor gives access to the current request. HttpRuntime.Cache becomes MemoryCache (Microsoft.Extensions.Caching.Memory or System.Runtime.Caching), HostingEnvironment.MapPath becomes IWebHostEnvironment.ContentRootPath, and MachineKey becomes the data protection API.

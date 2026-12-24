since: 3.0

# Synchronous reading and writing in ASP.NET Core
Since ASP.NET Core 3.0, reading Request.Body or writing Response.Body synchronously throws InvalidOperationException. Use ReadToEndAsync, CopyToAsync and WriteAsync. If the code cannot be made asynchronous, set `options.AllowSynchronousIO = true` for Kestrel or IISServerOptions.

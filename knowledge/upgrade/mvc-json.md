since: 3.0

# JSON in ASP.NET Core
Since ASP.NET Core 3.0, System.Text.Json reads and writes JSON instead of Newtonsoft.Json. Public fields disappear from responses, 10.0 is written as 10, and attributes from Newtonsoft.Json such as [JsonProperty] are ignored. To keep the old responses, add the package Microsoft.AspNetCore.Mvc.NewtonsoftJson in the version of .NET, and call `.AddNewtonsoftJson()` after AddMvc or AddControllers.

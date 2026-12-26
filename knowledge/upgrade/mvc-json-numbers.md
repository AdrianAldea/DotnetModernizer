since: 5

# Numbers as text in JSON requests
Since ASP.NET Core 5, controllers accept a JSON request in which a number is written as text, such as {"hours":"3"}. Before, System.Text.Json refused it and the answer was 400. To keep that, call `.AddJsonOptions(options => options.JsonSerializerOptions.NumberHandling = JsonNumberHandling.Strict)` after AddControllers or AddMvc. JsonNumberHandling is in System.Text.Json.Serialization. Applications with AddNewtonsoftJson are not affected.

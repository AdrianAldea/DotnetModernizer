// Shows what the notes in knowledge/upgrade claim about ASP.NET Core 2.x. Each line starts with the name
// of a note. test_claims.py runs this program on several versions and checks the results.

using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net.Http;
using System.Text;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Hosting.Server.Features;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.DependencyInjection;
#if NET5_0_OR_GREATER
using System.Text.Json.Serialization;
using Microsoft.AspNetCore.Mvc.ModelBinding;
using Microsoft.AspNetCore.Mvc.ModelBinding.Binders;
#endif

public static class Program
{
    public static void Main()
    {
        Show("mvc-routing", "/things/1", services => services.AddMvc().AddApplicationPart(typeof(Program).Assembly), app => app.UseMvc());
        Show("mvc-routing fix", "/things/1", AddOldMvc, app => app.UseMvc());
        Show("mvc-json text", "/things/text", AddOldMvc, app => app.UseMvc());
        Show("mvc-json date", "/things/date", AddOldMvc, app => app.UseMvc());
        Show("mvc-json keys", "/things/keys", AddOldMvc, app => app.UseMvc());
        Show("mvc-json fields", "/things/fields", AddOldMvc, app => app.UseMvc());
        Show("mvc-json number", "/things/number", AddOldMvc, app => app.UseMvc());
        Show("mvc-json-numbers", "/things/input", AddOldMvc, app => app.UseMvc(), "{\"count\": \"5\"}");
        Show("mvc-dates", "/things/when?at=2022-03-01T08:00:00Z", AddOldMvc, app => app.UseMvc());
#if NET5_0_OR_GREATER
        Show("mvc-json-numbers fix", "/things/input", AddStrictMvc, app => app.UseMvc(), "{\"count\": \"5\"}");
        Show("mvc-dates fix", "/things/when?at=2022-03-01T08:00:00Z", AddStrictMvc, app => app.UseMvc());
#endif
        Show("synchronous-io", "/", services => { }, app => app.Run(ReadAll), "body");
    }

    private static void AddOldMvc(IServiceCollection services)
    {
#if NETCOREAPP2_1
        services.AddMvc().AddApplicationPart(typeof(Program).Assembly);
#else
        services.AddMvc(options => options.EnableEndpointRouting = false);
#endif
    }

#if NET5_0_OR_GREATER
    private static void AddStrictMvc(IServiceCollection services)
    {
        services.AddMvc(options =>
            {
                options.EnableEndpointRouting = false;
                options.ModelBinderProviders.RemoveType<DateTimeModelBinderProvider>();
            })
            .AddJsonOptions(options => options.JsonSerializerOptions.NumberHandling = JsonNumberHandling.Strict);
    }
#endif

    private static System.Threading.Tasks.Task ReadAll(HttpContext context)
    {
        string text;
        try
        {
            text = new StreamReader(context.Request.Body).ReadToEnd();
        }
        catch (InvalidOperationException error)
        {
            text = error.GetType().Name;
        }

        return context.Response.WriteAsync(text);
    }

    private static void Show(
        string name, string path, Action<IServiceCollection> services, Action<IApplicationBuilder> app, string body = null)
    {
        string text;
        try
        {
            using (var host = new WebHostBuilder().UseKestrel().CaptureStartupErrors(false).UseUrls("http://127.0.0.1:0")
                .ConfigureServices(services).Configure(app).Build())
            using (var client = new HttpClient())
            {
                host.Start();
                var address = host.ServerFeatures.Get<IServerAddressesFeature>().Addresses.First() + path;
                var response = body == null
                    ? client.GetAsync(address).Result
                    : client.PostAsync(address, new StringContent(body, Encoding.UTF8, "application/json")).Result;
                var answer = response.IsSuccessStatusCode ? response.Content.ReadAsStringAsync().Result : "";
                text = (int)response.StatusCode + " " + answer;
            }
        }
        catch (Exception error)
        {
            text = error.GetType().Name;
        }

        Console.WriteLine(name + ": " + text);
    }
}

[Route("things")]
public class ThingsController : Controller
{
    [HttpGet("{id:int}")]
    public string Get(int id) => "thing " + id;

    [HttpGet("text")]
    public object Text() => new { Text = "Müller & Söhne <x>" };

    [HttpGet("date")]
    public object Date() => new { At = new DateTime(2020, 1, 31, 10, 0, 0, 120) };

    [HttpGet("keys")]
    public object Keys() => new Dictionary<string, int> { { "FirstKey", 1 } };

    [HttpGet("fields")]
    public object Fields() => new WithField { Name = "x" };

    [HttpGet("number")]
    public object Number() => new { Price = 10m, Ratio = 2.0 };

    [HttpGet("when")]
    public object When(DateTime at) => new { At = at };

    [HttpPost("input")]
    public object Input([FromBody] Order order) => new { Count = order == null ? -1 : order.Count };
}

public class WithField
{
    public string Name;
}

public class Order
{
    public int Count { get; set; }
}

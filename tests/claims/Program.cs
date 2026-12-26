// Shows what the notes in knowledge/upgrade claim. Each line starts with the name of a note.
// test_claims.py runs this program on several .NET versions and checks the results.

using System.Globalization;
using System.Linq.Expressions;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;

var big = double.Parse("1e12");
int[] ids = { 1, 3 };
Expression<Func<int, bool>> implicitCall = id => ids.Contains(id);
Expression<Func<int, bool>> explicitCall = id => Enumerable.Contains(ids, id);
string[] linqMethods =
{
    "MinBy", "MaxBy", "DistinctBy", "UnionBy", "IntersectBy", "ExceptBy", "Chunk", "CountBy", "AggregateBy", "Index",
    "LeftJoin", "RightJoin", "Shuffle",
};
byte[] salt = { 1, 2, 3, 4, 5, 6, 7, 8 };

Show("float-to-integer", () => (int)big);
Show("float-to-integer NaN", () => (int)double.Parse("NaN"));
Show("float-to-integer fix", () => big is >= int.MinValue and <= int.MaxValue ? (int)big : int.MinValue);
Show("documents-folder is home", () => Folder(Environment.SpecialFolder.Personal) == Folder(Environment.SpecialFolder.UserProfile));
Show("span-in-expression", () => implicitCall.Compile(preferInterpretation: true)(3));
Show("span-in-expression fix", () => explicitCall.Compile(preferInterpretation: true)(3));
Show("password-derivation", () => Convert.ToHexString(new Rfc2898DeriveBytes("p", salt, 1000).GetBytes(8)));
Show("password-derivation fix", () => Convert.ToHexString(Rfc2898DeriveBytes.Pbkdf2("p", salt, 1000, HashAlgorithmName.SHA1, 8)));
Show("configuration-null", () => Read("{\"A\":null}")["A"] == null ? "null" : "empty");
Show("configuration-arrays", () => string.Join(",", Read("{\"Numbers\":[1,\"x\",3]}").Get<Options>().Numbers));
Show("container-validation", () =>
{
    using var host = new HostBuilder().UseEnvironment("Development")
        .ConfigureServices(services => services.AddSingleton<NeedsMissingService>()).Build();
    return "built";
});
Show("background-service", () =>
{
    var log = new List<string>();
    using var host = new HostBuilder().ConfigureServices(services =>
    {
        services.AddSingleton(log);
        services.AddHostedService<Worker>();
    }).Build();
    host.Start();
    lock (log) { log.Add("started"); }
    Thread.Sleep(600);
    lock (log) { return string.Join(", ", log); }
});
Show("buffered-write flushes", () =>
{
    var inner = new CountingStream();
    var buffered = new BufferedStream(inner, 4);
    for (var i = 0; i < 9; i++) { buffered.WriteByte(1); }
    return inner.Flushes;
});
Show("date-parsing", () => DateOnly.TryParse("2020-01-31", CultureInfo.InvariantCulture, DateTimeStyles.AssumeUniversal, out _));
Show("decimal-conversion", () => (decimal)double.Parse("0.1234567890123456789"));
Show("decimal-conversion fix", () => decimal.Parse(double.Parse("0.1234567890123456789").ToString("G15")));
Show("double-rounding", () => Math.Round(double.Parse("2.675"), 2));
Show("double-rounding fix", () => Math.Round(decimal.Parse(double.Parse("2.675").ToString("G15")), 2));
Show("binary-formatter NaN", () => JsonSerializer.Serialize(double.NaN));
Show("binary-formatter fix", () => string.Join(" ", new[] { double.NaN, double.NegativeInfinity, 1.5 }.Select(Copy)));
Show("own-extension-methods numbers", () => Array.Empty<int>().MinBy(number => number));
Show("own-extension-methods texts", () => Array.Empty<string>().MinBy(text => text.Length) ?? "null");
Show("own-extension-methods names", () => string.Join(" ", linqMethods.Where(IsInDotNet)));
Show("culture-search", () => "abc".IndexOf("\0"));
#if NET8_0_OR_GREATER
Show("json-names", () => JsonSerializer.Serialize<Shape>(new Circle { Kind = "x" }));
Show("http-client-handler", () =>
{
    var name = "";
    var services = new ServiceCollection();
    services.AddHttpClient("a").ConfigurePrimaryHttpMessageHandler((handler, _) => name = handler.GetType().Name);
    using var provider = services.BuildServiceProvider();
    provider.GetRequiredService<IHttpClientFactory>().CreateClient("a");
    return name;
});
#endif

static bool IsInDotNet(string name) => typeof(Enumerable).GetMethods().Any(method => method.Name == name);

static string Copy(double value)
{
    var options = new JsonSerializerOptions { NumberHandling = JsonNumberHandling.AllowNamedFloatingPointLiterals };
    return JsonSerializer.Deserialize<double>(JsonSerializer.Serialize(value, options), options)
        .ToString(CultureInfo.InvariantCulture);
}

static string Folder(Environment.SpecialFolder folder) => Environment.GetFolderPath(folder);

static IConfiguration Read(string json) =>
    new ConfigurationBuilder().AddJsonStream(new MemoryStream(Encoding.UTF8.GetBytes(json))).Build();

static void Show(string name, Func<object> read)
{
    string text;
    try { text = read().ToString(); }
    catch (Exception error) { text = error.GetType().Name; }
    Console.WriteLine($"{name}: {text}");
}

class Options { public int[] Numbers { get; set; } }
class Missing { }
class NeedsMissingService { public NeedsMissingService(Missing missing) { } }

class Worker : BackgroundService
{
    private readonly List<string> _log;
    public Worker(List<string> log) => _log = log;
    protected override Task ExecuteAsync(CancellationToken token)
    {
        Thread.Sleep(200);
        lock (_log) { _log.Add("first part"); }
        return Task.CompletedTask;
    }
}

class CountingStream : MemoryStream
{
    public int Flushes { get; private set; }
    public override void Flush() => Flushes++;
}

#if NET8_0_OR_GREATER
[JsonDerivedType(typeof(Circle), "circle")]
#endif
class Shape { [JsonPropertyName("$type")] public string Kind { get; set; } }
class Circle : Shape { }

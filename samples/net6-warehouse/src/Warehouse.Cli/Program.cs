using Warehouse;

var catalog = new Catalog();
var shipping = new ShippingCalculator();

Show("Shipping", () => string.Join(", ", catalog.All.Select(p => $"{p.Name}: {shipping.Method(p)}")));
Show("Selection", () => string.Join(", ", catalog.FindMany(new[] { 1, 3 }).Select(p => p.Name)));
Show("Clone", () => new ProductCloner().Clone(catalog.All[1]).Name);
Show("Hash", () => new PasswordHasher().Hash("secret", new byte[] { 1, 2, 3, 4, 5, 6, 7, 8 }));
Show("Exports", () => new ExportFolder().Path.Replace(Environment.GetEnvironmentVariable("HOME") ?? "", "~"));

static void Show(string name, Func<string> read)
{
    try
    {
        Console.WriteLine($"{name}: {read()}");
    }
    catch (Exception error)
    {
        Console.WriteLine($"{name}: {error.GetType().Name}");
    }
}

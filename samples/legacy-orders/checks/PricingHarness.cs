// Compiled twice, once against the legacy source and once against the migrated source.
// Both programs read the same cases; their outputs must match exactly.
using System;
using System.Globalization;
using System.IO;
using System.Text.Json;
#if LEGACY
using LegacyOrders;
#else
using Orders;
#endif

public static class Harness
{
    public static void Main(string[] args)
    {
        CultureInfo.CurrentCulture = CultureInfo.InvariantCulture;
        using var cases = JsonDocument.Parse(File.ReadAllText(args[0]));
        foreach (var item in cases.RootElement.EnumerateArray())
        {
            var order = new Order();
            foreach (var line in item.GetProperty("lines").EnumerateArray())
            {
                order.Lines.Add(new OrderLine
                {
                    Sku = "SKU",
                    Quantity = line[0].GetInt32(),
                    UnitPrice = line[1].GetDecimal(),
                });
            }
            var customer = new Customer { Name = "Test", Tier = item.GetProperty("tier").GetString() };
            string result;
            try { result = new PricingCalculator().CalculateTotal(order, customer).ToString(); }
            catch (Exception error) { result = "threw " + error.GetType().Name; }
            Console.WriteLine(item.GetProperty("name").GetString() + " => " + result);
        }
    }
}

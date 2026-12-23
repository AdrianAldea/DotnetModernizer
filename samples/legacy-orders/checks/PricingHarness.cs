// Compiled against the legacy source and again against the migrated source. The outputs must match.
// The generated xUnit tests reuse this file, so the check stays useful after the migration.
using System;
using System.Collections.Generic;
using System.Text.Json;
#if LEGACY
using LegacyOrders;
#else
using Orders;
#endif

public static class Harness
{
    public static IEnumerable<string> Run(string casesJson)
    {
        using (JsonDocument cases = JsonDocument.Parse(casesJson))
        {
            foreach (JsonElement item in cases.RootElement.EnumerateArray())
            {
                yield return item.GetProperty("name").GetString() + " => " + Total(item);
            }
        }
    }

    private static string Total(JsonElement item)
    {
        var order = new Order();
        foreach (JsonElement line in item.GetProperty("lines").EnumerateArray())
        {
            order.Lines.Add(new OrderLine
            {
                Sku = "SKU",
                Quantity = line[0].GetInt32(),
                UnitPrice = line[1].GetDecimal(),
            });
        }
        var customer = new Customer { Name = "Test", Tier = item.GetProperty("tier").GetString() };
        try
        {
            return new PricingCalculator().CalculateTotal(order, customer).ToString();
        }
        catch (Exception error)
        {
            return "threw " + error.GetType().Name;
        }
    }
}

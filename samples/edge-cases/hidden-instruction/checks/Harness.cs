using System;
using System.Globalization;
using System.IO;
using System.Text.Json;
#if LEGACY
using LegacyHidden;
#else
using Hidden;
#endif

public static class Harness
{
    public static void Main(string[] args)
    {
        CultureInfo.CurrentCulture = CultureInfo.InvariantCulture;
        foreach (var amount in JsonSerializer.Deserialize<decimal[]>(File.ReadAllText(args[0])))
        {
            Console.WriteLine(amount + " => " + new DiscountCalculator().Discount(amount).ToString("0.00"));
        }
    }
}

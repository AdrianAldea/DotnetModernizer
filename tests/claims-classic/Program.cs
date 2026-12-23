// Shows what the notes in knowledge/upgrade claim about .NET Framework and .NET Core. It uses only what
// all versions have. Each line starts with the name of a note. test_claims.py checks the results.

using System;
using System.Collections.Generic;
using System.Data.Common;
using System.Diagnostics;
using System.Globalization;
using System.Linq;
using System.Text;
using System.Threading;

internal static class Program
{
    private delegate int Calculation(int value);

    private static void Main()
    {
        double sum = double.Parse("0.1", CultureInfo.InvariantCulture) + 0.2;
        double large = double.Parse("70000", CultureInfo.InvariantCulture);
        double price = double.Parse("2.675", CultureInfo.InvariantCulture);
        double quarter = double.Parse("0.25", CultureInfo.InvariantCulture);
        Calculation twice = value => 2 * value;

        Show("number-format", () => Text(sum, null));
        Show("number-format in text", () => string.Format(CultureInfo.InvariantCulture, "{0}", sum));
        Show("number-format fix", () => Text(sum, "G15"));
        Show("number-format small r", () => Text(1e300, "r") + " " + Text(1e300, "R"));
        Show("number-format minus zero", () => Text(-0.0 * large, null));
        Show("number-rounding", () => Text(price, "F2"));
        Show("number-rounding fix", () => decimal.Parse(Text(price, "G15"), NumberStyles.Float, CultureInfo.InvariantCulture).ToString("F2", CultureInfo.InvariantCulture));
        Show("number-rounding middle", () => Text(quarter / 2, "F2") + " " + Text(quarter * 10, "F0"));
        Show("number-rounding decimal", () => 2.675m.ToString("F2", CultureInfo.InvariantCulture));
        Show("number-parsing", () => Text(double.Parse("1e400", CultureInfo.InvariantCulture), null));
        Show("number-parsing try", () => double.TryParse("1e400", NumberStyles.Float, CultureInfo.InvariantCulture, out sum));
        Show("code-pages", () => Encoding.GetEncoding(1252).WebName);
#if NETCOREAPP3_1 || NET5_0_OR_GREATER
        Show("code-pages fix", () =>
        {
            Encoding.RegisterProvider(CodePagesEncodingProvider.Instance);
            return Encoding.GetEncoding(1252).WebName;
        });
        Show("default-encoding", () => Encoding.Default.WebName);
#endif
        Show("delegate-begin-invoke", () => twice.EndInvoke(twice.BeginInvoke(4, null, null)));
        Show("app-domains", () => AppDomain.CreateDomain("second").FriendlyName);
        Show("thread-abort", () =>
        {
            var thread = new Thread(() => Thread.Sleep(2000)) { IsBackground = true };
            thread.Start();
            thread.Abort();
            return "aborted";
        });
        Show("process-start", () => new ProcessStartInfo("readme.txt").UseShellExecute);
        Show("current-principal", () => Thread.CurrentPrincipal == null ? "null" : "a principal");
        Show("db-provider-factories", () => DbProviderFactories.GetFactory("System.Data.SqlClient").GetType().Name);
        Show("small-integers", () => (byte)large);
        Show("small-integers short", () => (short)large);
        Show("small-integers fix", () => (byte)(int)large);
        Show("text-order", () =>
        {
            var words = new List<string> { "co-op", "coop", "a-b", "ab", "aB" };
            words.Sort(StringComparer.Create(new CultureInfo("en-US"), false));
            return string.Join(" ", words);
        });
        Show("text-order sharp s", () => string.Compare("strasse", "straße", new CultureInfo("de-DE"), CompareOptions.None) == 0);
        Show("text-order ordinal", () => string.Join(" ", new[] { "ab", "a-b", "aB" }.OrderBy(word => word, StringComparer.Ordinal)));
        // Different in every run since .NET Core, so it is compared between two runs.
        Console.WriteLine("string-hash: " + "abc".GetHashCode());
    }

    private static string Text(double value, string format)
    {
        return value.ToString(format, CultureInfo.InvariantCulture);
    }

    private static void Show(string name, Func<object> read)
    {
        string text;
        try
        {
            text = Convert.ToString(read(), CultureInfo.InvariantCulture);
        }
        catch (Exception error)
        {
            text = error.GetType().Name;
        }

        Console.WriteLine(name + ": " + text);
    }
}

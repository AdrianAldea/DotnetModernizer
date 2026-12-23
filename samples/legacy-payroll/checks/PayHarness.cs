// Compiled twice, once against the legacy source and once against the migrated source.
// Both programs read the same cases; their outputs must match exactly.
using System;
using System.Globalization;
using System.IO;
using System.Text.Json;
#if LEGACY
using LegacyPayroll;
#else
using Payroll;
#endif

public static class Harness
{
    public static void Main(string[] args)
    {
        CultureInfo.CurrentCulture = CultureInfo.InvariantCulture;
        using var cases = JsonDocument.Parse(File.ReadAllText(args[0]));
        foreach (var item in cases.RootElement.EnumerateArray())
        {
            var timesheet = new Timesheet { EmployeeId = 1 };
            foreach (var entry in item.GetProperty("entries").EnumerateArray())
            {
                timesheet.Entries.Add(new TimeEntry
                {
                    WorkDate = DateTime.Parse(entry[0].GetString()),
                    Minutes = entry[1].GetInt32(),
                });
            }
            var employee = new Employee
            {
                EmployeeId = 1,
                FullName = "Test",
                Site = item.GetProperty("site").GetString(),
                HourlyRate = item.GetProperty("rate").GetDecimal(),
            };
            string result;
            // Two decimals, so 100.0 and 100.00 count as the same amount.
            try { result = new PayCalculator().CalculateGross(timesheet, employee).ToString("0.00"); }
            catch (Exception error) { result = "threw " + error.GetType().Name; }
            Console.WriteLine(item.GetProperty("name").GetString() + " => " + result);
        }
    }
}

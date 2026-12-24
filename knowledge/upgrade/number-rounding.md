since: 3.0

# Formatting double and float with a fixed number of decimals
Formats such as F2, N2, C, P and 0.00 rounded the 15-digit decimal text up to .NET Core 2.2 and in .NET Framework. Since .NET Core 3.0 they round the exact binary value, so 2.675.ToString("F2") gives 2.67 instead of 2.68, and 0.125 gives 0.12 instead of 0.13. Amounts on invoices change by a cent without any error. To keep the old text, go through 15 digits: `decimal.Parse(value.ToString("G15", CultureInfo.InvariantCulture), NumberStyles.Float, CultureInfo.InvariantCulture).ToString("F2")`. A plain cast to decimal is not enough from .NET 11 on. Values that are decimal already do not change.

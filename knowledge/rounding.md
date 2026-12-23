# Decimal rounding
Math.Round(decimal, int) uses banker's rounding (MidpointRounding.ToEven) in both .NET Framework and modern .NET. Do not switch to AwayFromZero during a migration: totals shift by a cent on midpoints. SQL Server ROUND and PostgreSQL round(numeric) both round midpoints away from zero, so moving a calculation between C# and SQL also changes results.

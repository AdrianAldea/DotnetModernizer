since: 11

# Converting double or float to decimal
Up to .NET 10, (decimal)value, Convert.ToDecimal(value) and new decimal(value) kept 15 significant digits. Since .NET 11 the exact binary value is converted, so (decimal)0.1234567890123456789 gives 0.1234567890123456773698862321 instead of 0.123456789012346. Rounding afterwards can give a different cent: 2.675 is slightly less than 2.675 in binary. To keep the old result: `decimal.Parse(value.ToString("G15", CultureInfo.InvariantCulture), NumberStyles.Float, CultureInfo.InvariantCulture)`. Better, use decimal from the start.

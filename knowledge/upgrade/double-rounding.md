since: 11

# Math.Round for double and float
Math.Round and MathF.Round with a number of digits return the correctly rounded value since .NET 11, so Math.Round(2.675, 2) gives 2.67 instead of 2.68. Use decimal for money. To keep the old result, round 15 digits: `Math.Round(decimal.Parse(value.ToString("G15", CultureInfo.InvariantCulture), NumberStyles.Float, CultureInfo.InvariantCulture), 2)`.

since: 9

# Casting double or float to an integer
Before .NET 9, a value that did not fit into int gave int.MinValue on x64 (long.MinValue for long), and so did NaN. Now it gives the largest or smallest value of the type, and NaN gives 0. A negative double cast to uint was a large number and is 0 now. Casts to byte and short change only for values that do not even fit into int. Code that used the negative result as a signal breaks silently. To keep the old result, test the range first: `value is >= int.MinValue and <= int.MaxValue ? (int)value : int.MinValue`. This also handles NaN. `double.ConvertToIntegerNative<int>(value)` gives the old result too, but it depends on the processor.

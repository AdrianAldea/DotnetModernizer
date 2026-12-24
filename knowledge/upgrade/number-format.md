since: 3.0

# Printing double and float without a format
Up to .NET Core 2.2 and in .NET Framework, a double printed at most 15 digits, so 0.1 + 0.2 printed 0.3. Since .NET Core 3.0 it prints as many digits as it takes to read back the same value: 0.30000000000000004. Negative zero prints -0 instead of 0, and the format "r" in lower case prints 1e+300 instead of 1E+300. This also affects string concatenation, interpolation, string.Format and Console.WriteLine. To keep the old text, use `value.ToString("G15")` for double and `value.ToString("G7")` for float.

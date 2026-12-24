since: 3.0

# Parsing numbers that are too large
double.Parse threw OverflowException for a value such as 1e400, and TryParse returned false. Since .NET Core 3.0 they return Infinity and true. Check the result with double.IsInfinity where the input comes from outside.

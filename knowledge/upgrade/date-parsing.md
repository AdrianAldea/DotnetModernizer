since: 11

# DateOnly.TryParse and TimeOnly.TryParse
Since .NET 11 these throw ArgumentException for a DateTimeStyles value that does not fit, such as AssumeUniversal, instead of returning false. Use DateTimeStyles.None.

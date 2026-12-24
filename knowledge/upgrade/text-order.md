since: 5

# Sorting and comparing text by culture
Since .NET 5, comparisons by culture use ICU on Windows too, instead of NLS. Hyphens now count when text is sorted, so "a-b" comes before "ab", and "strasse" no longer equals "straße". This affects string.Compare, CompareTo, List.Sort and OrderBy for text. Use StringComparer.Ordinal where the order only has to be stable. `<RuntimeHostConfigurationOption Include="System.Globalization.UseNls" Value="true" />` in the project file brings the old behavior back, but only on Windows.

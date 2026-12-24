since: 5

# Text search by culture
Since .NET 5, IndexOf, StartsWith and EndsWith with a string argument use ICU on Windows too. Control characters can be ignored, so IndexOf("\\0") returns 0. Pass StringComparison.Ordinal for identifiers, paths and protocol text. Keep the culture comparison for text that people read.

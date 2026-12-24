since: 1.0

# Encodings such as Windows-1252
Encoding.GetEncoding(1252) and other code pages work in .NET Framework. In .NET they throw NotSupportedException or ArgumentException at run time until the provider is registered. Call `Encoding.RegisterProvider(CodePagesEncodingProvider.Instance);` once at the start of the program, or use `CodePagesEncodingProvider.Instance.GetEncoding(1252)` in one place. Do not replace 1252 with Latin1: characters such as € and Š differ.

since: 1.0

# Encoding.Default
In .NET Framework, Encoding.Default is the code page of Windows, for example Windows-1252. In .NET it is always UTF-8, so files and messages for other systems change without an error. If the old encoding matters, name it: `CodePagesEncodingProvider.Instance.GetEncoding(1252)`.

since: 10

# LINQ for IAsyncEnumerable is part of .NET
System.Linq.AsyncEnumerable is included since .NET 10. The package System.Linq.Async defines the same methods, so calls become ambiguous (CS0121). Remove the package, or move to its version 7. Some methods changed their name, for example SelectAwait is now Select.

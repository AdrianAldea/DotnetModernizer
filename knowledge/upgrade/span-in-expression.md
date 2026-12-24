since: 10

# Contains on arrays inside expression trees
C# 14 converts arrays to spans, so `ids.Contains(x.Id)` binds to MemoryExtensions.Contains. Inside an Expression this fails at run time with ArgumentException, and older LINQ providers cannot translate it. Call the LINQ version explicitly: `Enumerable.Contains(ids, x.Id)`, or convert the array to a List<T> or IEnumerable<T> before the lambda.

# Non-generic collections
Replace ArrayList with List<T> and Hashtable with Dictionary<TKey, TValue>. A Hashtable compares string keys case-sensitively, so use StringComparer.Ordinal. A Hashtable returns null for a missing key; a Dictionary indexer throws KeyNotFoundException, so use TryGetValue.

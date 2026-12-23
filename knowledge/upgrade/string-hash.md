since: 1.0

# string.GetHashCode
In .NET Framework the hash code of a text is the same in every run. In .NET it is different in every process. Stored or transmitted hash codes, and logic such as `GetHashCode() % shards`, stop working. Use a fixed algorithm such as SHA256 or XxHash instead. Existing stored values cannot be recreated, unless the old algorithm is copied.

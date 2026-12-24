since: 8

# Serialization constructors on exceptions (SYSLIB0051)
Constructors that take SerializationInfo and StreamingContext, and GetObjectData overrides, are obsolete because they only served BinaryFormatter. Delete them, together with the Serializable attribute, unless your own code calls them.

since: 8

# BinaryFormatter
Using BinaryFormatter is a compile error (SYSLIB0011) and it is disabled at run time in .NET 8. From .NET 9 it always throws, and the setting that enabled it is gone. For deep copies, serialize and deserialize with System.Text.Json, or copy the properties. Check that every property has a public getter and setter, because System.Text.Json skips the others. Data that was already saved in the binary format needs a conversion step while the old version still runs.

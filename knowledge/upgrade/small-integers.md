since: 11

# Casting double or float to byte, sbyte, short, ushort or char
Up to .NET 10, (byte)70000.0 kept the lowest bits of the number and gave 112. Since .NET 11 a value that does not fit gives the largest or smallest value of the type: 255. To keep the old result, cast through int: `(byte)(int)value`.

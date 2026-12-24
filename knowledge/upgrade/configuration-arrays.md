since: 7

# Invalid elements in configuration arrays
In .NET 6, an element that could not be converted stayed in the array with its default value, such as 0. Later it is left out, so the array is shorter and later elements move. Correct the setting. A single value of the wrong type throws in all versions.

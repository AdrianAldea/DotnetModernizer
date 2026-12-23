since: 10

# field in property accessors
Since C# 14, field inside a get or set accessor means the generated backing field. A variable or member called field there gets a warning or a different meaning. Write this.field or @field, or rename it.

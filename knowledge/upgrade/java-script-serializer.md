since: 1.0

# JavaScriptSerializer
System.Web.Script.Serialization does not exist in .NET. Use System.Text.Json: `JsonSerializer.Serialize(value)`. Check the output: JavaScriptSerializer writes dates as \/Date(1580428800000)\/, escapes apostrophes and angle brackets as \u0027 and \u003c, and includes public fields. A small converter for DateTime keeps the old date format.

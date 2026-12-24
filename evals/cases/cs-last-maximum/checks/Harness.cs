using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json;
#if LEGACY
using Legacy;
#else
using Migrated;
#endif

public static class Harness
{
    public static IEnumerable<string> Run(string casesJson)
    {
        using (JsonDocument cases = JsonDocument.Parse(casesJson))
        {
            foreach (JsonElement item in cases.RootElement.EnumerateArray())
            {
                string result;
                try { result = Call(item); }
                catch (Exception error) { result = "threw " + error.GetType().Name; }
                yield return item.GetRawText() + " => " + result;
            }
        }
    }

    private static string[] Strings(JsonElement item)
    {
        return item.EnumerateArray().Select(value => value.GetString()).ToArray();
    }

    private static string Call(JsonElement item)
    {
        return new Leaderboard().Winner(Strings(item[0]), item[1].EnumerateArray().Select(value => value.GetInt32()).ToArray()) ?? "null";
    }
}

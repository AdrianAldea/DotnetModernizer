// Calls one method with many edge cases and prints what it does, one line for each call.
//
// The same program runs with the old and the new version of a solution. edges.py compares the lines.
// It must compile with every SDK from .NET Core 2.1 on and run on Mono, so it uses C# 7.3 and no packages.
//
// Arguments: type, method, parameter types with commas, seconds for one call, how many calls may not end,
// then the numbers (n:5) and texts (s:abc) from the code of the method.
//
// Nothing here may depend on the .NET version: the names of the cases and the texts of numbers must be equal.

using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace ModernizerProbe
{
    /// <summary>This member cannot be called. The message says why.</summary>
    public sealed class CannotProbe : Exception
    {
        public CannotProbe(string message) : base(message) { }
    }

    /// <summary>One possible value. It is made again for every call, because a call can change it.</summary>
    public sealed class Candidate
    {
        public Candidate(string label, Func<object> make)
        {
            Label = label;
            Make = make;
        }

        public string Label { get; }
        public Func<object> Make { get; }
    }

    public static class Program
    {
        private const int MaxCalls = 400;
        private const int MaxSeconds = 20; // the sandbox stops the program after 60

        public static void Main(string[] args)
        {
            var output = Console.Out;
            try
            {
                Run(args, output);
            }
            catch (CannotProbe reason)
            {
                output.WriteLine("! " + reason.Message);
            }
            output.Flush();
            Environment.Exit(0); // calls that did not end still run
        }

        private static void Run(string[] args, TextWriter output)
        {
            var type = FindType(args[0]);
            var method = FindMethod(type, args[1], args[2].Length == 0 ? new string[0] : args[2].Split(','));
            var limit = TimeSpan.FromSeconds(int.Parse(args[3], CultureInfo.InvariantCulture));
            var hangsLeft = int.Parse(args[4], CultureInfo.InvariantCulture);
            var values = new Values(type.Assembly, args.Skip(5));

            var axes = method.GetParameters().Select(values.Of).ToList();
            var isInstance = !method.IsStatic && !method.IsConstructor;
            if (isInstance)
            {
                // Without an object there is no call.
                axes.Insert(0, values.Of(type).Where(candidate => candidate.Label != "null").ToList());
            }

            var clock = Stopwatch.StartNew();
            foreach (var row in Values.Combine(axes, MaxCalls))
            {
                var labels = row.Select(candidate => candidate.Label).ToList();
                var name = isInstance ? labels[0] + "." + method.Name
                    : method.IsConstructor ? "new " + type.Name : type.Name + "." + method.Name;
                output.Write(name + "(" + string.Join(", ", labels.Skip(isInstance ? 1 : 0)) + ") => ");
                output.Flush(); // if the call ends the program, this line shows which one it was

                string result = null;
                var worker = new Thread(() => result = Observe(method, isInstance, row)) { IsBackground = true };
                worker.Start();
                var isDone = worker.Join(limit);
                output.WriteLine(isDone ? result : "did not finish");
                if ((!isDone && --hangsLeft == 0) || clock.Elapsed.TotalSeconds > MaxSeconds)
                {
                    return;
                }
            }
        }

        private static string Observe(MethodBase method, bool isInstance, Candidate[] row)
        {
            var printed = new StringWriter();
            string text;
            try
            {
                var values = row.Select(candidate => candidate.Make()).ToArray();
                var before = values.Select(Text.Of).ToArray();
                Console.SetOut(printed);
                var arguments = isInstance ? values.Skip(1).ToArray() : values;
                var constructor = method as ConstructorInfo;
                var result = constructor != null
                    ? constructor.Invoke(arguments)
                    : method.Invoke(isInstance ? values[0] : null, arguments);
                text = Text.Of(Finished(result));
                arguments.CopyTo(values, isInstance ? 1 : 0); // Invoke puts the values of out and ref here
                for (var index = 0; index < values.Length; index++)
                {
                    var after = Text.Of(values[index]);
                    if (after != before[index])
                    {
                        text += (isInstance && index == 0 ? ", object is now " : ", argument is now ") + after;
                    }
                }
            }
            catch (Exception error)
            {
                text = Text.OfError(error);
            }
            var lines = printed.ToString();
            return lines.Length == 0 ? text : text + ", printed " + Text.Of(lines);
        }

        /// <summary>Wait for a task and return its result.</summary>
        private static object Finished(object result)
        {
            var kind = result?.GetType();
            if (kind != null && kind.FullName.StartsWith("System.Threading.Tasks.ValueTask"))
            {
                result = kind.GetMethod("AsTask").Invoke(result, null);
            }
            var task = result as Task;
            if (task == null)
            {
                return result;
            }
            task.GetAwaiter().GetResult();
            var value = task.GetType().GetProperty("Result")?.GetValue(task);
            return value?.GetType().Name == "VoidTaskResult" ? null : value;
        }

        private static Type FindType(string name)
        {
            foreach (var file in Directory.GetFiles(AppContext.BaseDirectory).OrderBy(file => file, StringComparer.Ordinal))
            {
                if (!file.EndsWith(".dll") && !file.EndsWith(".exe"))
                {
                    continue;
                }
                try
                {
                    var type = Assembly.LoadFrom(file).GetType(name);
                    if (type != null)
                    {
                        return type;
                    }
                }
                catch (Exception error) when (error is BadImageFormatException || error is IOException)
                {
                    // a native library, or a file that belongs to the build
                }
            }
            throw new CannotProbe("its type was not found");
        }

        private static MethodBase FindMethod(Type type, string name, string[] parameters)
        {
            const BindingFlags all = BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Static
                | BindingFlags.Instance | BindingFlags.DeclaredOnly;
            var methods = type.GetMembers(all).OfType<MethodBase>()
                .Where(method => method.Name == name && method.GetParameters().Length == parameters.Length).ToList();
            var exact = methods.Where(method => method.GetParameters()
                .Select(parameter => parameter.ParameterType.Name.TrimEnd('&')).SequenceEqual(parameters)).ToList();
            var found = exact.Count > 0 ? exact : methods;
            if (found.Count != 1)
            {
                throw new CannotProbe("it was not found");
            }
            return found[0];
        }
    }

    /// <summary>Makes up values for a type. The first one is ordinary, the others are edge cases.</summary>
    public sealed class Values
    {
        private const int MaxDepth = 3;
        private const int MaxObjects = 60;

        private readonly Assembly _assembly;
        private readonly List<string> _texts = new List<string>();
        private readonly List<decimal> _numbers = new List<decimal>();
        private readonly Dictionary<Type, List<Candidate>> _known = new Dictionary<Type, List<Candidate>>();

        public Values(Assembly assembly, IEnumerable<string> literals)
        {
            _assembly = assembly;
            foreach (var literal in literals)
            {
                var text = literal.Substring(2);
                if (literal[0] == 's')
                {
                    _texts.Add(text);
                }
                else if (decimal.TryParse(text, NumberStyles.Float, CultureInfo.InvariantCulture, out var number)
                    && Math.Abs(number) < 1e18m)
                {
                    _numbers.AddRange(new[] { number, number - 1, number + 1, -number });
                }
            }
        }

        public List<Candidate> Of(Type type)
        {
            return Of(type, 0);
        }

        /// <summary>The method never sees the old value of an out parameter.</summary>
        public List<Candidate> Of(ParameterInfo parameter)
        {
            return parameter.IsOut && parameter.ParameterType.IsByRef
                ? new List<Candidate> { new Candidate("out", () => null) } : Of(parameter.ParameterType);
        }

        /// <summary>
        /// Every value of every position together with ordinary values first, because these cases are easy to read.
        /// Then all combinations, or a selection that is the same in every run.
        /// </summary>
        public static IEnumerable<Candidate[]> Combine(List<List<Candidate>> axes, int limit)
        {
            if (axes.Any(axis => axis.Count == 0))
            {
                yield break;
            }
            var seen = new HashSet<string>();
            bool IsNew(Candidate[] row) => seen.Add(string.Join("\n", row.Select(item => item.Label)));

            var ordinary = axes.Select(axis => axis[0]).ToArray();
            IsNew(ordinary);
            yield return ordinary;
            for (var position = 0; position < axes.Count; position++)
            {
                foreach (var candidate in axes[position].Skip(1))
                {
                    var row = (Candidate[])ordinary.Clone();
                    row[position] = candidate;
                    if (seen.Count < limit && IsNew(row))
                    {
                        yield return row;
                    }
                }
            }
            var total = axes.Aggregate(1.0, (product, axis) => product * axis.Count);
            uint state = 12345;
            // More tries than cases, because a random selection repeats itself.
            for (var number = 0; number < (total <= limit ? total : limit * 4) && seen.Count < limit; number++)
            {
                var rest = number;
                var row = axes.Select(axis =>
                {
                    int index;
                    if (total <= limit)
                    {
                        index = rest % axis.Count;
                        rest /= axis.Count;
                    }
                    else
                    {
                        state = unchecked(state * 1664525u + 1013904223u);
                        index = (int)((state >> 8) % (uint)axis.Count);
                    }
                    return axis[index];
                }).ToArray();
                if (IsNew(row))
                {
                    yield return row;
                }
            }
        }

        private List<Candidate> Of(Type type, int depth)
        {
            if (type.IsByRef)
            {
                type = type.GetElementType();
            }
            // Objects inside of objects get fewer details, so only the outermost level can be reused.
            if (depth == 0 && _known.TryGetValue(type, out var known))
            {
                return known;
            }
            var result = Simple(type) ?? Collection(type, depth) ?? Object(type, depth);
            if (depth == 0)
            {
                _known[type] = result;
            }
            return result;
        }

        private static List<Candidate> Constants(params object[] values)
        {
            return values.Select(value => new Candidate(Text.Of(value), () => value)).ToList();
        }

        private List<Candidate> Simple(Type type)
        {
            if (Nullable.GetUnderlyingType(type) is Type inner)
            {
                return Of(inner, 1).Concat(Constants(new object[] { null })).ToList();
            }
            if (type.IsEnum)
            {
                var names = Enum.GetValues(type).Cast<object>().Distinct().Take(20).ToList();
                names.Add(Enum.ToObject(type, 99));
                return Constants(names.ToArray());
            }
            switch (Type.GetTypeCode(type))
            {
                case TypeCode.Boolean:
                    return Constants(true, false);
                case TypeCode.Char:
                    return Constants(new object[] { 'a', 'A', '0', ' ', '\0', '\n', 'é', 'ß', 'İ' }
                        .Concat(_texts.Where(text => text.Length > 0).Select(text => (object)text[0])).ToArray());
                case TypeCode.String:
                    return Constants(new object[]
                    {
                        "a", null, "", " ", " a b ", "A", "ab", "a-b", "é", "ß", "İ", "0", "-1", "1.5", "1,5", "99999999999",
                        "a,b,,c", "a\r\nb\n", "2024-02-29", "<a href=\"x\">&amp;</a>", new string('x', 300),
                    }.Concat(_texts).Concat(_texts.Select(text => text.ToUpperInvariant())).ToArray());
                case TypeCode.Double:
                    return Constants(Fractions().Concat(new object[]
                    {
                        1e10, -1e10, 1e19, -1e19, 1e300, double.MaxValue, double.MinValue, double.Epsilon,
                        double.NaN, double.PositiveInfinity, double.NegativeInfinity,
                    }).ToArray());
                case TypeCode.Single:
                    return Constants(Fractions().Select(value => (object)Convert.ToSingle(value)).Concat(new object[]
                    {
                        1e10f, -1e10f, 1e19f, float.MaxValue, float.MinValue, float.NaN,
                        float.PositiveInfinity, float.NegativeInfinity,
                    }).ToArray());
                case TypeCode.Decimal:
                    return Constants(Fractions().Select(value => (object)Convert.ToDecimal(value))
                        .Concat(new object[] { 1.00m, 1e10m, decimal.MaxValue, decimal.MinValue }).ToArray());
                case TypeCode.DateTime:
                    return Constants(Dates().Cast<object>().ToArray());
                case TypeCode.SByte:
                case TypeCode.Byte:
                case TypeCode.Int16:
                case TypeCode.UInt16:
                case TypeCode.Int32:
                case TypeCode.UInt32:
                case TypeCode.Int64:
                case TypeCode.UInt64:
                    return Constants(Integers(type).ToArray());
            }
            if (type == typeof(TimeSpan))
            {
                return Constants(TimeSpan.FromMinutes(90), TimeSpan.Zero, TimeSpan.FromMinutes(-90), TimeSpan.FromTicks(1),
                    new TimeSpan(5, 0, 0), new TimeSpan(1, 2, 3, 4, 567), TimeSpan.MaxValue, TimeSpan.MinValue);
            }
            if (type == typeof(DateTimeOffset))
            {
                return Constants(new DateTimeOffset(2024, 2, 29, 13, 45, 30, TimeSpan.FromHours(2)),
                    new DateTimeOffset(2023, 12, 31, 23, 59, 59, TimeSpan.Zero), DateTimeOffset.MinValue, DateTimeOffset.MaxValue);
            }
            if (type == typeof(Guid))
            {
                return Constants(new Guid("01234567-89ab-cdef-0123-456789abcdef"), Guid.Empty);
            }
            if (type == typeof(object))
            {
                return Constants(1, null, "a", 1.5);
            }
            if (type == typeof(Uri))
            {
                return Constants(new Uri("http://localhost/a?b=c"), null, new Uri("a/b c", UriKind.Relative));
            }
            if (type == typeof(CancellationToken))
            {
                return new List<Candidate> { new Candidate("CancellationToken.None", () => CancellationToken.None) };
            }
            if (type == typeof(CultureInfo) || type == typeof(IFormatProvider))
            {
                return new[] { "en-US", "ro-RO", "tr-TR", "" }.Select(name =>
                    new Candidate("CultureInfo(" + Text.Of(name) + ")", () => new CultureInfo(name, false))).ToList();
            }
            if (type == typeof(Encoding))
            {
                return new[] { "utf-8", "us-ascii", "utf-16" }.Select(name =>
                    new Candidate("Encoding(" + name + ")", () => Encoding.GetEncoding(name))).ToList();
            }
            if (type == typeof(Stream) || type == typeof(MemoryStream))
            {
                return new[] { 3, 0, 20000 }.Select(size => new Candidate("Stream(" + size + " bytes)", () =>
                    new MemoryStream(Enumerable.Range(0, size).Select(number => (byte)(number * 7)).ToArray()))).ToList();
            }
            if (type == typeof(StringBuilder))
            {
                return new[] { "a", "" }.Select(text =>
                    new Candidate("StringBuilder(" + Text.Of(text) + ")", () => new StringBuilder(text))).ToList();
            }
            return null;
        }

        private IEnumerable<object> Fractions()
        {
            return new object[] { 1.0, 0.0, -1.0, 0.5, -0.5, 1.5, 2.5, 2.675, 0.1, 100.0, 1234567.891 }
                .Concat(_numbers.Select(number => (object)(double)number));
        }

        private IEnumerable<object> Integers(Type type)
        {
            var limits = new[] { "MaxValue", "MinValue" }.Select(name => type.GetField(name).GetValue(null)).ToList();
            var numbers = new[] { 1m, 0m, -1m, 2m, 3m, 10m, 100m, 255m, 65536m }.Concat(_numbers)
                .Where(number => number == Math.Truncate(number)
                    && number <= Convert.ToDecimal(limits[0]) && number >= Convert.ToDecimal(limits[1]));
            return numbers.Select(number => Convert.ChangeType(number, type, CultureInfo.InvariantCulture)).Concat(limits);
        }

        private static IEnumerable<DateTime> Dates()
        {
            yield return new DateTime(2024, 2, 29, 13, 45, 30);
            yield return new DateTime(2023, 12, 31, 23, 59, 59, DateTimeKind.Utc);
            yield return new DateTime(2024, 1, 31, 0, 0, 0, DateTimeKind.Local);
            yield return DateTime.MinValue;
            yield return DateTime.MaxValue;
        }

        private List<Candidate> Collection(Type type, int depth)
        {
            if (type.IsArray)
            {
                var element = type.GetElementType();
                return type.GetArrayRank() > 1 ? null : Lists(element, depth, "[]", items =>
                {
                    var array = Array.CreateInstance(element, items.Count);
                    for (var index = 0; index < items.Count; index++)
                    {
                        array.SetValue(items[index], index);
                    }
                    return array;
                });
            }
            if (!type.IsGenericType || !type.Namespace.StartsWith("System.Collections.Generic"))
            {
                return null;
            }
            var arguments = type.GetGenericArguments();
            if (arguments.Length == 1)
            {
                var list = typeof(List<>).MakeGenericType(arguments);
                foreach (var kind in new[] { list, typeof(HashSet<>).MakeGenericType(arguments) }.Where(type.IsAssignableFrom))
                {
                    return Lists(arguments[0], depth, kind == list ? "List" : "HashSet", items =>
                    {
                        var made = Activator.CreateInstance(kind);
                        var add = kind.GetMethod("Add");
                        items.ForEach(item => add.Invoke(made, new[] { item }));
                        return made;
                    });
                }
            }
            var dictionary = arguments.Length == 2 ? typeof(Dictionary<,>).MakeGenericType(arguments) : null;
            if (dictionary == null || !type.IsAssignableFrom(dictionary))
            {
                return null;
            }
            var values = Of(arguments[1], depth + 1);
            return Lists(arguments[0], depth, "Dictionary", keys =>
            {
                var made = (IDictionary)Activator.CreateInstance(dictionary);
                for (var index = 0; index < keys.Count; index++)
                {
                    if (keys[index] != null)
                    {
                        made[keys[index]] = values[index % values.Count].Make();
                    }
                }
                return made;
            });
        }

        private List<Candidate> Lists(Type element, int depth, string name, Func<List<object>, object> make)
        {
            var items = Of(element, depth + 1);
            var selections = new List<List<Candidate>> { items.Take(3).ToList(), new List<Candidate>() };
            selections.AddRange(items.Take(8).Select(item => new List<Candidate> { item }));
            selections.Add(items.Take(30).ToList());
            selections.Add(items.Take(5).Concat(items.Take(5)).Reverse().ToList()); // repeated, in another order
            return selections.Select(chosen => new Candidate(
                name + "[" + string.Join(", ", chosen.Select(item => item.Label)) + "]",
                () => make(chosen.Select(item => item.Make()).ToList()))).Concat(Constants(new object[] { null })).ToList();
        }

        private List<Candidate> Object(Type type, int depth)
        {
            if (depth > MaxDepth && !type.IsValueType)
            {
                return Constants(new object[] { null }); // a type that contains itself would never end
            }
            if (type.Name.StartsWith("ILogger") && type.Namespace == "Microsoft.Extensions.Logging")
            {
                var logger = type.Assembly.GetType("Microsoft.Extensions.Logging.Abstractions.NullLogger"
                    + (type.IsGenericType ? "`1" : ""));
                if (logger != null)
                {
                    logger = type.IsGenericType ? logger.MakeGenericType(type.GetGenericArguments()) : logger;
                    var instance = (logger.GetField("Instance")?.GetValue(null) ?? logger.GetProperty("Instance")?.GetValue(null));
                    return new List<Candidate> { new Candidate("logger", () => instance) };
                }
            }
            var isOwn = Text.IsOwn(type);
            if (isOwn && (type.IsInterface || type.IsAbstract))
            {
                foreach (var other in _assembly.GetTypes().OrderBy(item => item.FullName, StringComparer.Ordinal))
                {
                    if (!other.IsAbstract && !other.IsInterface && !other.ContainsGenericParameters && type.IsAssignableFrom(other))
                    {
                        try
                        {
                            return Object(other, depth);
                        }
                        catch (CannotProbe)
                        {
                            // perhaps the next one works
                        }
                    }
                }
            }
            if (!isOwn && type.FullName != "System.DateOnly" && type.FullName != "System.TimeOnly"
                || type.IsAbstract || typeof(Delegate).IsAssignableFrom(type) || type.ContainsGenericParameters)
            {
                throw new CannotProbe("it needs a value of the type " + type.Name + ", which cannot be made up");
            }

            var constructors = type.GetConstructors()
                .Where(item => !(item.GetParameters().Length == 1 && item.GetParameters()[0].ParameterType == type)) // a copy
                .OrderByDescending(item => item.GetParameters().Length).ThenBy(item => item.ToString(), StringComparer.Ordinal).ToList();
            CannotProbe reason = null;
            foreach (var constructor in constructors)
            {
                try
                {
                    var parameters = constructor.GetParameters();
                    var axes = parameters.Select(parameter => Of(parameter.ParameterType, depth + 1)).ToList();
                    return Objects(type, constructor, parameters, axes, depth);
                }
                catch (CannotProbe error)
                {
                    reason = error;
                }
            }
            if (type.IsValueType)
            {
                return Objects(type, null, new ParameterInfo[0], new List<List<Candidate>>(), depth);
            }
            throw reason ?? new CannotProbe("it needs a value of the type " + type.Name + ", which has no public constructor");
        }

        private List<Candidate> Objects(
            Type type, ConstructorInfo constructor, ParameterInfo[] parameters, List<List<Candidate>> axes, int depth)
        {
            var properties = new List<PropertyInfo>();
            foreach (var property in type.GetProperties(BindingFlags.Public | BindingFlags.Instance)
                .OrderBy(item => item.Name, StringComparer.Ordinal))
            {
                var isParameter = parameters.Any(item => string.Equals(item.Name, property.Name, StringComparison.OrdinalIgnoreCase));
                if (isParameter || property.GetSetMethod() == null || property.GetIndexParameters().Length > 0)
                {
                    continue;
                }
                try
                {
                    axes.Add(Of(property.PropertyType, depth + 1));
                    properties.Add(property);
                }
                catch (CannotProbe)
                {
                    // keeps the value that the constructor gives it
                }
            }
            var result = new List<Candidate>();
            foreach (var row in Combine(axes, depth == 0 ? MaxObjects * 4 : MaxObjects))
            {
                var chosen = row;
                Func<object> make = () =>
                {
                    var values = chosen.Select(item => item.Make()).ToArray();
                    var first = values.Take(parameters.Length).ToArray();
                    var made = constructor == null ? Activator.CreateInstance(type) : constructor.Invoke(first);
                    for (var index = 0; index < properties.Count; index++)
                    {
                        properties[index].SetValue(made, values[parameters.Length + index]);
                    }
                    return made;
                };
                try
                {
                    make();
                }
                catch (Exception)
                {
                    continue; // the type refuses these values, so its methods never see them
                }
                var parts = chosen.Take(parameters.Length).Select(item => item.Label).ToList();
                parts.AddRange(properties.Select((property, index) =>
                    property.Name + " = " + chosen[parameters.Length + index].Label));
                result.Add(new Candidate("new " + type.Name + "(" + string.Join(", ", parts) + ")", make));
            }
            if (result.Count == 0)
            {
                throw new CannotProbe("no value of the type " + type.Name + " could be made");
            }
            return type.IsValueType ? result : result.Concat(Constants(new object[] { null })).ToList();
        }
    }

    /// <summary>Writes values as text that is the same in every version of .NET.</summary>
    public static class Text
    {
        private const int MaxDepth = 5;
        private const int MaxItems = 100;
        private const int MaxLength = 500;

        public static string Of(object value)
        {
            return Of(value, 0);
        }

        public static string OfError(Exception error)
        {
            while ((error is TargetInvocationException || error is AggregateException) && error.InnerException != null)
            {
                error = error.InnerException;
            }
            // Whether somebody checks for null or just runs into it makes no difference worth reporting.
            return error is NullReferenceException || error is ArgumentNullException
                ? "threw because of null" : "threw " + error.GetType().Name;
        }

        /// <summary>Microsoft signs its assemblies. Their types can have other properties in every version.</summary>
        public static bool IsOwn(Type type)
        {
            return !type.IsPrimitive && (type.Assembly.GetName().GetPublicKeyToken() ?? new byte[0]).Length == 0;
        }

        private static string Of(object value, int depth)
        {
            var culture = CultureInfo.InvariantCulture;
            switch (value)
            {
                case null:
                    return "null";
                case string text:
                    return Quote(text);
                case char letter:
                    return "'" + Escape(letter.ToString()) + "'";
                case bool flag:
                    return flag ? "true" : "false";
                case double number:
                    return Number(number);
                case float number:
                    return Number(number);
                case decimal number:
                    return number.ToString(culture) + "m";
                case DateTime time:
                    return time.ToString("yyyy-MM-ddTHH:mm:ss.FFFFFFF", culture) + (time.Kind == DateTimeKind.Unspecified ? "" : " " + time.Kind);
                case DateTimeOffset time:
                    return time.ToString("yyyy-MM-ddTHH:mm:ss.FFFFFFFzzz", culture);
                case Exception error:
                    return error.GetType().Name;
                case Delegate _:
                    return "a delegate";
                case StringBuilder builder:
                    return "StringBuilder(" + Quote(builder.ToString()) + ")";
                case MemoryStream stream:
                    return Stream(stream);
            }
            var type = value.GetType();
            if (type.IsEnum)
            {
                return type.Name + "." + value;
            }
            if (type.IsPrimitive)
            {
                return ((IFormattable)value).ToString(null, culture);
            }
            if (depth == MaxDepth)
            {
                return "...";
            }
            var space = type.Namespace ?? "";
            if (space == "System" && (type.Name.StartsWith("Tuple`") || type.Name.StartsWith("ValueTuple`"))
                || type.Name.StartsWith("KeyValuePair`") || (IsOwn(type) && !(value is IEnumerable)))
            {
                return Members(value, type, depth);
            }
            if (value is IEnumerable items)
            {
                var shown = items.Cast<object>().Take(MaxItems + 1).Select(item => Of(item, depth + 1)).ToList();
                return "[" + string.Join(", ", shown.Take(MaxItems)) + (shown.Count > MaxItems ? ", ..." : "") + "]";
            }
            var described = value is IFormattable formattable ? formattable.ToString(null, culture) : value.ToString();
            return described == type.ToString() ? NameOf(type) : Quote(described);
        }

        private static string Members(object value, Type type, int depth)
        {
            var parts = new List<string>();
            foreach (var member in type.GetMembers(BindingFlags.Public | BindingFlags.Instance)
                .OrderBy(item => item.Name, StringComparer.Ordinal))
            {
                var property = member as PropertyInfo;
                var field = member as FieldInfo;
                if (field == null && (property?.GetGetMethod() == null || property.GetIndexParameters().Length > 0))
                {
                    continue;
                }
                string text;
                try
                {
                    text = Of(field != null ? field.GetValue(value) : property.GetValue(value), depth + 1);
                }
                catch (TargetInvocationException error)
                {
                    text = OfError(error);
                }
                parts.Add(member.Name + " = " + text);
            }
            return NameOf(type) + "(" + string.Join(", ", parts) + ")";
        }

        /// <summary>The compiler chooses names such as &lt;Lines&gt;d__3, and another version chooses others.</summary>
        private static string NameOf(Type type)
        {
            return type.Name.Contains("<") ? "object" : type.Name;
        }

        private static string Stream(MemoryStream stream)
        {
            try
            {
                return "Stream(at " + stream.Position + " of " + stream.Length + " bytes, " + Checksum(stream.ToArray()) + ")";
            }
            catch (ObjectDisposedException)
            {
                return "Stream(closed, " + Checksum(stream.ToArray()) + ")";
            }
        }

        // Older versions print -0 as 0, and they do not find the shortest text that gives the same number.
        private static string Number(double number)
        {
            var culture = CultureInfo.InvariantCulture;
            if (number == 0)
            {
                return double.IsNegativeInfinity(1 / number) ? "-0.0" : "0.0";
            }
            var text = number.ToString("G15", culture);
            var isExact = double.IsNaN(number) || double.IsInfinity(number)
                || (double.TryParse(text, NumberStyles.Float, culture, out var parsed) && parsed == number);
            return WithPoint(isExact ? text : number.ToString("G17", culture));
        }

        private static string Number(float number)
        {
            var culture = CultureInfo.InvariantCulture;
            if (number == 0)
            {
                return Number((double)number) + "f";
            }
            var text = number.ToString("G7", culture);
            var isExact = float.IsNaN(number) || float.IsInfinity(number)
                || (float.TryParse(text, NumberStyles.Float, culture, out var parsed) && parsed == number);
            return WithPoint(isExact ? text : number.ToString("G9", culture)) + "f";
        }

        /// <summary>1.0 is a double and 1 is an integer.</summary>
        private static string WithPoint(string text)
        {
            return text.All(letter => char.IsDigit(letter) || letter == '-') ? text + ".0" : text;
        }

        private static string Quote(string text)
        {
            var shown = text.Length <= MaxLength ? text : text.Substring(0, MaxLength);
            var rest = text.Length <= MaxLength ? "" : "... (" + text.Length + " characters, " + Checksum(Encoding.Unicode.GetBytes(text)) + ")";
            return "\"" + Escape(shown) + "\"" + rest;
        }

        private static string Escape(string text)
        {
            var result = new StringBuilder();
            foreach (var letter in text)
            {
                switch (letter)
                {
                    case '\\': result.Append("\\\\"); break;
                    case '"': result.Append("\\\""); break;
                    case '\r': result.Append("\\r"); break;
                    case '\n': result.Append("\\n"); break;
                    case '\t': result.Append("\\t"); break;
                    default:
                        // Unlike a letter such as é, these cannot be seen or could end the line.
                        var isShown = char.IsLetterOrDigit(letter) || (letter >= ' ' && letter < (char)127);
                        result.Append(isShown ? letter.ToString() : "\\u" + ((int)letter).ToString("x4", CultureInfo.InvariantCulture));
                        break;
                }
            }
            return result.ToString();
        }

        private static string Checksum(byte[] data)
        {
            var hash = data.Aggregate(2166136261u, (current, item) => unchecked((current ^ item) * 16777619u));
            return "checksum " + hash.ToString("x8", CultureInfo.InvariantCulture);
        }
    }
}

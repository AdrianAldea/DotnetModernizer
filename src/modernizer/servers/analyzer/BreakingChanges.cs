// Finds code whose behavior changes in a newer .NET version although it still compiles.
// The compiler reports removed and obsolete APIs, so they are not repeated here.
// Each rule names the first version with the new behavior. 1 stands for every difference between
// .NET Framework and .NET.

using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.CSharp.Syntax;

public sealed record BreakingChange(string Id, decimal Since, string Description, int Line);

public static class BreakingChangeFinder
{
    public static IReadOnlyList<BreakingChange> Find(SyntaxNode root, SemanticModel model) =>
        [.. root.DescendantNodes()
            .Select(node => (node, change: Classify(node, model)))
            .Where(item => item.change is not null)
            .Select(item => item.change! with
            {
                Line = item.node.GetLocation().GetLineSpan().StartLinePosition.Line + 1,
            })
            .Distinct()];

    private static BreakingChange? Classify(SyntaxNode node, SemanticModel model) => node switch
    {
        CastExpressionSyntax cast when IsFloatingToInteger(cast, model)
            => new("float-to-integer", 9, "Values that do not fit the integer type now become its largest or smallest value", 0),

        CastExpressionSyntax cast when IsFloating(cast.Expression, model)
                && Special(cast.Type, model) is SpecialType.System_Byte or SpecialType.System_SByte
                    or SpecialType.System_Int16 or SpecialType.System_UInt16 or SpecialType.System_Char
            => new("small-integers", 11, "Values that do not fit the integer type now become its largest or smallest value", 0),

        CastExpressionSyntax cast when IsFloating(cast.Expression, model)
                && Special(cast.Type, model) is SpecialType.System_Decimal
            => new("decimal-conversion", 11, "The conversion to decimal no longer stops after 15 digits", 0),

        CastExpressionSyntax { Type: var type } when type.ToString().EndsWith("HttpClientHandler")
            => new("http-handler-cast", 9, "Handlers made by HttpClientFactory are SocketsHttpHandler now, so this cast can fail", 0),

        MemberAccessExpressionSyntax { Name.Identifier.Text: "Personal" or "MyDocuments" } folder
            when folder.Expression.ToString().EndsWith("SpecialFolder")
            => new("documents-folder", 8, "On Linux and macOS this is the Documents folder now, not the home folder", 0),

        ObjectCreationExpressionSyntax { Type: var type } when type.ToString().EndsWith("BinaryFormatter")
            => new("binary-formatter", 8, "BinaryFormatter is disabled in .NET 8 and always throws from .NET 9", 0),

        ClassDeclarationSyntax { BaseList: { } bases } type when IsBackgroundService(type, bases)
            => new("background-service", 10, "All of ExecuteAsync runs in the background now, so startup no longer waits for its first part", 0),

        ObjectCreationExpressionSyntax { Type: var type, ArgumentList.Arguments.Count: > 0 }
            when type.ToString().EndsWith("ProcessStartInfo")
            => ProcessStart,

        MemberAccessExpressionSyntax { Name.Identifier.Text: "Default" } member
            when model.GetSymbolInfo(member).Symbol is IPropertySymbol property
                && property.ContainingType.ToDisplayString() == "System.Text.Encoding"
            => new("default-encoding", 1, "This is always UTF-8 now, not the code page of Windows", 0),

        MemberAccessExpressionSyntax { Name.Identifier.Text: "CurrentPrincipal" } member
            when member.Expression.ToString().EndsWith("Thread")
            => new("current-principal", 1, "This is null now until somebody sets it", 0),

        SimpleNameSyntax { Identifier.Text: "AddMvc" or "AddControllers" or "AddControllersWithViews", Parent: MemberAccessExpressionSyntax } name
            when !UsesNewtonsoft(name)
            => new("mvc-json-numbers", 5, "JSON requests are accepted now when a number is written as text, such as \"3\"", 0),

        ParameterSyntax parameter when IsDateFromAddress(parameter)
            => new("mvc-dates", 5, "A date from the address with Z or an offset is UTC now, not local time", 0),

        InterpolationSyntax hole when IsFloating(hole.Expression, model)
            => hole.FormatClause is { } format ? Formatted(format.FormatStringToken.ValueText) : Unformatted,

        BinaryExpressionSyntax { RawKind: (int)SyntaxKind.AddExpression } sum
            when model.GetTypeInfo(sum).Type?.SpecialType == SpecialType.System_String
                && (IsFloating(sum.Left, model) || IsFloating(sum.Right, model))
            => Unformatted,

        InvocationExpressionSyntax call when Resolve(call, model) is { } method => ClassifyCall(call, method, model),

        // Types of ASP.NET Core are not known here, so these are recognized by name.
        InvocationExpressionSyntax { Expression: MemberAccessExpressionSyntax { Name.Identifier.Text: var name } }
            => ClassifyByName(name),

        _ => null,
    };

    private static readonly BreakingChange ProcessStart =
        new("process-start", 1, "Documents and web addresses no longer open unless UseShellExecute is set to true", 0);

    private static readonly BreakingChange Unformatted =
        new("number-format", 3, "double and float print more digits, such as 0.30000000000000004 instead of 0.3", 0);

    // G and R formats state the number of digits themselves.
    private static BreakingChange? Formatted(string format) =>
        format is "" or "G" ? Unformatted
        : format[0] is 'G' or 'g' or 'R' or 'r' or 'X' or 'x' ? null
        : new("number-rounding", 3, "double and float are rounded from their exact value, so 2.675 gives 2.67 instead of 2.68", 0);

    private static BreakingChange? ClassifyByName(string name) => name switch
    {
        "UseMvc" or "UseMvcWithDefaultRoute"
            => new("mvc-routing", 3, "This throws at startup unless endpoint routing is turned off", 0),
        "AddMvc" or "AddMvcCore"
            => new("mvc-json", 3, "Responses are written by System.Text.Json now, which leaves out fields and Newtonsoft attributes", 0),
        "SetCompatibilityVersion"
            => new("compatibility-version", 11, "This method does not exist any more. It has had no effect since 3.0", 0),
        _ => null,
    };

    private static BreakingChange? ClassifyCall(InvocationExpressionSyntax call, IMethodSymbol method, SemanticModel model)
    {
        var type = method.ContainingType.ToDisplayString();
        return (type, method.Name) switch
        {
            (_, "BeginInvoke" or "EndInvoke") when method.ContainingType.TypeKind == TypeKind.Delegate
                => new("delegate-begin-invoke", 1, "Delegates throw PlatformNotSupportedException here", 0),

            ("System.AppDomain", "CreateDomain")
                => new("app-domains", 1, "Only one application domain exists, so this always throws", 0),

            ("System.Threading.Thread", "Abort" or "Suspend" or "Resume")
                => new("thread-abort", 1, "This always throws PlatformNotSupportedException", 0),

            ("System.Diagnostics.Process", "Start") when method.IsStatic && !method.Parameters[0].Type.Name.EndsWith("Info")
                => ProcessStart,

            ("System.Data.Common.DbProviderFactories", "GetFactory")
                => new("db-provider-factories", 1, "No provider is known until the program registers it", 0),

            ("System.Text.Encoding", "GetEncoding") when !IsBuiltInEncoding(call, model)
                => new("code-pages", 1, "Code pages such as 1252 are unknown until their provider is registered", 0),

            ("string", "GetHashCode")
                => new("string-hash", 1, "The hash code of a text is different in every run of the program", 0),

            ("string", "Compare" or "CompareTo") when !method.Parameters.Any(parameter => parameter.Type.Name == "StringComparison")
                => new("text-order", 5, "Text is compared by ICU on Windows too, which orders hyphens and ß differently", 0),

            ("double" or "float", "ToString")
                => method.Parameters is [{ Type.SpecialType: SpecialType.System_String }, ..]
                    ? model.GetConstantValue(call.ArgumentList.Arguments[0].Expression) is { HasValue: true, Value: string format }
                        ? Formatted(format)
                        : null
                    : Unformatted,

            ("System.Console", "Write" or "WriteLine") when method.Parameters is [{ Type.SpecialType: SpecialType.System_Double or SpecialType.System_Single }]
                => Unformatted,

            ("System.Convert", "ToDecimal")
                when method.Parameters[0].Type.SpecialType is SpecialType.System_Double or SpecialType.System_Single
                => new("decimal-conversion", 11, "The conversion to decimal no longer stops after 15 digits", 0),

            ("System.Linq.Enumerable" or "System.MemoryExtensions", "Contains" or "SequenceEqual")
                when IsArrayCall(call, model) && IsInsideExpressionTree(call, model)
                => new("span-in-expression", 10, "C# 14 picks the span version of this method for arrays, which expression trees cannot run", 0),

            ("System.IO.BufferedStream", "WriteByte")
                => new("buffered-write", 10, "A full buffer is no longer flushed to the underlying stream by WriteByte", 0),

            ("System.Math" or "System.MathF", "Round")
                when method.Parameters[0].Type.SpecialType is SpecialType.System_Double or SpecialType.System_Single
                    && method.Parameters.Any(parameter => parameter.Type.SpecialType == SpecialType.System_Int32)
                => new("double-rounding", 11, "Rounding double or float to decimals is more exact now, so the last digit can differ", 0),

            ("string", "IndexOf" or "LastIndexOf" or "StartsWith" or "EndsWith")
                when method.Parameters is [{ Type.SpecialType: SpecialType.System_String }]
                => new("culture-search", 5, "Text search by culture uses ICU on all systems, which treats some characters differently", 0),

            _ => null,
        };
    }

    private static IMethodSymbol? Resolve(InvocationExpressionSyntax call, SemanticModel model)
    {
        var info = model.GetSymbolInfo(call);
        return info.Symbol as IMethodSymbol ?? info.CandidateSymbols.OfType<IMethodSymbol>().FirstOrDefault();
    }

    private static SpecialType? Special(SyntaxNode node, SemanticModel model) => model.GetTypeInfo(node).Type?.SpecialType;

    private static bool IsFloating(ExpressionSyntax expression, SemanticModel model) =>
        Special(expression, model) is SpecialType.System_Double or SpecialType.System_Single
        && !model.GetConstantValue(expression).HasValue;

    // UTF-8, UTF-16, UTF-32, ASCII and Latin1 are always available.
    private static bool IsBuiltInEncoding(InvocationExpressionSyntax call, SemanticModel model) =>
        model.GetConstantValue(call.ArgumentList.Arguments[0].Expression) switch
        {
            { HasValue: true, Value: int page } => page is 65001 or 1200 or 1201 or 12000 or 12001 or 20127 or 28591,
            { HasValue: true, Value: string name } => name.ToLowerInvariant()
                is "utf-8" or "utf-16" or "utf-16be" or "utf-32" or "us-ascii" or "ascii" or "iso-8859-1" or "latin1",
            _ => false,
        };

    // Before .NET 11, casts to byte and short changed only for enormous values. Reporting them for .NET 9 is noise.
    private static bool IsFloatingToInteger(CastExpressionSyntax cast, SemanticModel model) =>
        model.GetTypeInfo(cast.Expression).Type?.SpecialType is SpecialType.System_Double or SpecialType.System_Single
        && model.GetTypeInfo(cast.Type).Type?.SpecialType is SpecialType.System_Int32 or SpecialType.System_UInt32
            or SpecialType.System_Int64 or SpecialType.System_UInt64
        && !model.GetConstantValue(cast.Expression).HasValue;

    private static bool IsBackgroundService(ClassDeclarationSyntax type, BaseListSyntax bases) =>
        bases.Types.Any(item => item.Type.ToString().EndsWith("BackgroundService"))
        && type.Members.OfType<MethodDeclarationSyntax>().Any(method => method.Identifier.Text == "ExecuteAsync");

    private static bool UsesNewtonsoft(SyntaxNode node) =>
        node.FirstAncestorOrSelf<StatementSyntax>()?.ToString().Contains("AddNewtonsoftJson") == true;

    // An action of a controller. Without [FromBody], its simple parameters come from the route or the query.
    private static bool IsDateFromAddress(ParameterSyntax parameter) =>
        parameter.Type?.ToString().TrimEnd('?') is "DateTime" or "System.DateTime"
        && parameter.Parent?.Parent is MethodDeclarationSyntax { Parent: ClassDeclarationSyntax type } method
        && method.Modifiers.Any(SyntaxKind.PublicKeyword)
        && !parameter.AttributeLists.ToString().Contains("FromBody")
        && (type.Identifier.Text.EndsWith("Controller") || type.AttributeLists.ToString().Contains("ApiController"));

    private static bool IsArrayCall(InvocationExpressionSyntax call, SemanticModel model) =>
        call.Expression is MemberAccessExpressionSyntax access
        && model.GetTypeInfo(access.Expression).Type is IArrayTypeSymbol;

    private static bool IsInsideExpressionTree(SyntaxNode node, SemanticModel model) =>
        node.Ancestors().OfType<LambdaExpressionSyntax>()
            .Any(lambda => model.GetTypeInfo(lambda).ConvertedType is INamedTypeSymbol { Name: "Expression" });
}

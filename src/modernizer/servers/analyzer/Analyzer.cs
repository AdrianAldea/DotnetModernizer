// Reads projects from input.json as { project: { file: source } } and prints, for every file,
// the types it declares, the files it depends on, its public API and its migration risks.
// Files with a name that starts with @ are only there for their types and do not appear in the output.
// It only parses and binds the code. It never runs it.
// With the argument "changes", the projects are the two versions "before" and "after", and it prints the
// methods that are different. With "calls", see OwnMethods.cs.

using System.Text.Json;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.CSharp.Syntax;

var projects = JsonSerializer.Deserialize<Dictionary<string, Dictionary<string, string>>>(
    File.ReadAllText("input.json"))!;
object output = args switch
{
    ["changes"] => ChangedMethodFinder.Find(projects["before"], projects["after"]),
    ["calls"] => OwnMethodCaller.Rewrite(projects["files"], projects["calls"]),
    _ => projects.ToDictionary(project => project.Key, project => ProjectAnalyzer.Analyze(project.Value)),
};
Console.WriteLine(JsonSerializer.Serialize(output, new JsonSerializerOptions(JsonSerializerDefaults.Web)));

public sealed record Risk(string Id, string Description, int Line);

public sealed record FileAnalysis(
    IReadOnlyList<string> Declares,
    IReadOnlyList<string> DependsOn,
    IReadOnlyList<string> Api,
    IReadOnlyList<Risk> Risks,
    IReadOnlyList<BreakingChange> BreakingChanges,
    bool ParseErrors);

public static class ProjectAnalyzer
{
    // System.Web and SqlClient are not here, so those names stay unresolved. The project's own types resolve.
    public static readonly MetadataReference[] References =
        [.. ((string)AppContext.GetData("TRUSTED_PLATFORM_ASSEMBLIES")!)
            .Split(Path.PathSeparator)
            .Where(path => Path.GetFileName(path) is var name && !name.StartsWith("Microsoft.CodeAnalysis"))
            .Select(path => MetadataReference.CreateFromFile(path))];

    public static Dictionary<string, FileAnalysis> Analyze(Dictionary<string, string> sources)
    {
        var trees = sources.Select(source => CSharpSyntaxTree.ParseText(source.Value, path: source.Key)).ToList();
        var compilation = CSharpCompilation.Create("Legacy", trees, References,
            new CSharpCompilationOptions(OutputKind.DynamicallyLinkedLibrary, allowUnsafe: true));
        return trees.Where(tree => !tree.FilePath.StartsWith('@'))
            .ToDictionary(tree => tree.FilePath, tree => Analyze(tree, compilation.GetSemanticModel(tree)));
    }

    private static FileAnalysis Analyze(SyntaxTree tree, SemanticModel model)
    {
        var root = tree.GetRoot();
        var types = root.DescendantNodes()
            .Where(node => node is BaseTypeDeclarationSyntax or DelegateDeclarationSyntax)
            .Select(node => model.GetDeclaredSymbol(node))
            .OfType<INamedTypeSymbol>()
            .Distinct<INamedTypeSymbol>(SymbolEqualityComparer.Default)
            .ToList();
        return new FileAnalysis(
            [.. types.Select(type => type.Name).Distinct().Order(StringComparer.Ordinal)],
            [.. DependsOn(tree, root, model, types).Order(StringComparer.Ordinal)],
            [.. types.Where(IsPublic).SelectMany(PublicApi)],
            RiskFinder.Find(root, model),
            BreakingChangeFinder.Find(root, model),
            tree.GetDiagnostics().Any(diagnostic => diagnostic.Severity == DiagnosticSeverity.Error));
    }

    private static HashSet<string> DependsOn(
        SyntaxTree tree, SyntaxNode root, SemanticModel model, List<INamedTypeSymbol> types)
    {
        var files = new HashSet<string>();
        void Add(ISymbol? symbol)
        {
            var type = symbol as INamedTypeSymbol ?? symbol?.ContainingType;
            foreach (var declaration in type?.OriginalDefinition.DeclaringSyntaxReferences ?? [])
            {
                files.Add(declaration.SyntaxTree.FilePath);
            }
        }

        foreach (var name in root.DescendantNodes().OfType<SimpleNameSyntax>())
        {
            var info = model.GetSymbolInfo(name);
            Add(info.Symbol ?? info.CandidateSymbols.FirstOrDefault());
        }
        types.ForEach(Add); // the parts of a partial type belong together
        files.Remove(tree.FilePath);
        return files;
    }

    private static bool IsPublic(ISymbol symbol) =>
        symbol.DeclaredAccessibility is Accessibility.Public or Accessibility.Protected
            or Accessibility.ProtectedOrInternal
        && (symbol.ContainingType is null || IsPublic(symbol.ContainingType));

    private static readonly SymbolDisplayFormat MemberFormat = new(
        memberOptions: SymbolDisplayMemberOptions.IncludeType | SymbolDisplayMemberOptions.IncludeParameters
            | SymbolDisplayMemberOptions.IncludeModifiers,
        parameterOptions: SymbolDisplayParameterOptions.IncludeType | SymbolDisplayParameterOptions.IncludeName
            | SymbolDisplayParameterOptions.IncludeParamsRefOut | SymbolDisplayParameterOptions.IncludeDefaultValue,
        propertyStyle: SymbolDisplayPropertyStyle.ShowReadWriteDescriptor,
        genericsOptions: SymbolDisplayGenericsOptions.IncludeTypeParameters,
        miscellaneousOptions: SymbolDisplayMiscellaneousOptions.UseSpecialTypes);

    private static IEnumerable<string> PublicApi(INamedTypeSymbol type)
    {
        yield return $"{type.TypeKind.ToString().ToLowerInvariant()} {type.Name}";
        foreach (var member in type.GetMembers())
        {
            if (IsPublic(member)
                && member is IMethodSymbol { MethodKind: MethodKind.Ordinary or MethodKind.Constructor }
                    or IPropertySymbol or IFieldSymbol or IEventSymbol
                && (!member.IsImplicitlyDeclared || member is IMethodSymbol { MethodKind: MethodKind.Constructor }))
            {
                yield return $"{type.Name}: {member.ToDisplayString(MemberFormat)}";
            }
        }
    }
}

public static class RiskFinder
{
    private static readonly Dictionary<string, (string Id, string Description)> Names = new()
    {
        ["SqlConnection"] = ("sqlclient", "SqlClient data access"),
        ["SqlCommand"] = ("sqlclient", "SqlClient data access"),
        ["SqlDataAdapter"] = ("sqlclient", "SqlClient data access"),
        ["DataSet"] = ("dataset", "DataSet or DataTable"),
        ["DataTable"] = ("dataset", "DataSet or DataTable"),
        ["DataRow"] = ("dataset", "DataSet or DataTable"),
        ["ConfigurationManager"] = ("configuration-manager", "ConfigurationManager settings"),
        ["ArrayList"] = ("non-generic-collection", "Non-generic collection"),
        ["Hashtable"] = ("non-generic-collection", "Non-generic collection"),
        ["BinaryFormatter"] = ("binary-formatter", "BinaryFormatter was removed from modern .NET"),
        ["ServiceHost"] = ("wcf", "WCF service hosting"),
        ["MarshalByRefObject"] = ("remoting", ".NET Remoting"),
        ["AppDomain"] = ("app-domain", "AppDomain isolation does not exist in modern .NET"),
    };

    public static IReadOnlyList<Risk> Find(SyntaxNode root, SemanticModel model)
    {
        var risks = new Dictionary<string, Risk>(); // the first place per kind is enough for a plan
        foreach (var node in root.DescendantNodes())
        {
            if (Classify(node, model) is var (id, description))
            {
                risks.TryAdd(id, new Risk(id, description, node.GetLocation().GetLineSpan().StartLinePosition.Line + 1));
            }
        }
        return [.. risks.Values.OrderBy(risk => risk.Line)];
    }

    private static (string, string)? Classify(SyntaxNode node, SemanticModel model) => node switch
    {
        IdentifierNameSyntax name when Names.TryGetValue(name.Identifier.Text, out var risk) => risk,

        MemberAccessExpressionSyntax { Expression: IdentifierNameSyntax { Identifier.Text: "HttpContext" } } access
            when access.Name.Identifier.Text == "Current" => ("httpcontext", "HttpContext.Current from System.Web"),

        BinaryExpressionSyntax binary when binary.IsKind(SyntaxKind.AddExpression)
            && binary.Parent is not BinaryExpressionSyntax
            && StartsWithSql(binary) && !model.GetConstantValue(binary).HasValue
            => ("sql-concatenation", "SQL built by concatenation (injection)"),

        InterpolatedStringExpressionSyntax text when text.Contents.OfType<InterpolationSyntax>().Any()
            && StartsWithSql(text) => ("sql-concatenation", "SQL built by concatenation (injection)"),

        BinaryExpressionSyntax division when division.IsKind(SyntaxKind.DivideExpression)
            && IsInteger(model.GetTypeInfo(division).Type) && ConvertedToFraction(division, model)
            => ("integer-division", "Integer division whose result becomes a decimal or double"),

        InvocationExpressionSyntax call when Resolve(call, model) is { } method => ClassifyCall(method),

        MemberAccessExpressionSyntax access when model.GetSymbolInfo(access).Symbol is IPropertySymbol
            { ContainingType.Name: "DateTime", Name: "Now" or "Today" }
            => ("local-time", "Uses the server's local time"),

        CatchClauseSyntax { Block.Statements.Count: 0 } => ("swallowed-exception", "Exception swallowed by an empty catch"),

        _ => null,
    };

    // A call with an unresolved argument, such as Parse(ConfigurationManager...), has only candidates.
    private static IMethodSymbol? Resolve(InvocationExpressionSyntax call, SemanticModel model)
    {
        var info = model.GetSymbolInfo(call);
        return info.Symbol as IMethodSymbol ?? info.CandidateSymbols.OfType<IMethodSymbol>()
            .FirstOrDefault(method => method.Parameters.Length == call.ArgumentList.Arguments.Count);
    }

    private static (string, string)? ClassifyCall(IMethodSymbol method) =>
        (method.ContainingType.ToDisplayString(), method.Name) switch
        {
            ("System.Math", "Round") when method.Parameters.All(parameter => parameter.Type.Name != "MidpointRounding")
                => ("implicit-rounding", "Decimal rounding with an implicit midpoint rule"),
            ("System.Convert", "ToInt32" or "ToInt64" or "ToInt16") when IsFraction(method.Parameters[0].Type)
                => ("convert-rounding", "Convert rounds to the nearest even integer; a cast truncates"),
            ("System.Collections.ArrayList", "Sort") when method.Parameters.IsEmpty
                => ("culture-sort", "Sort that compares strings by culture"),
            ("decimal" or "double" or "float" or "System.DateTime", "Parse" or "TryParse")
                when method.Parameters.All(parameter => parameter.Type.Name != "IFormatProvider")
                => ("culture-parsing", "Parsing that depends on the server's culture"),
            _ => null,
        };

    private static bool StartsWithSql(SyntaxNode expression)
    {
        var text = expression.DescendantTokens()
            .FirstOrDefault(token => token.Kind() is SyntaxKind.StringLiteralToken or SyntaxKind.InterpolatedStringTextToken)
            .ValueText?.TrimStart() ?? "";
        return new[] { "SELECT ", "INSERT ", "UPDATE ", "DELETE ", "EXEC " }
            .Any(verb => text.StartsWith(verb, StringComparison.OrdinalIgnoreCase));
    }

    private static bool ConvertedToFraction(ExpressionSyntax expression, SemanticModel model)
    {
        while (expression.Parent is ParenthesizedExpressionSyntax parent)
        {
            expression = parent;
        }
        return IsFraction(model.GetTypeInfo(expression).ConvertedType)
            || (expression.Parent is CastExpressionSyntax cast && IsFraction(model.GetTypeInfo(cast).Type));
    }

    private static bool IsInteger(ITypeSymbol? type) =>
        type?.SpecialType is SpecialType.System_Int32 or SpecialType.System_Int64 or SpecialType.System_Int16;

    private static bool IsFraction(ITypeSymbol? type) =>
        type?.SpecialType is SpecialType.System_Decimal or SpecialType.System_Double or SpecialType.System_Single;
}

// Compares two versions of the same files and lists the methods whose code is different.
// Formatting and comments do not count. The files are only parsed and bound, never run.

using System.Globalization;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.CSharp.Syntax;

/// <param name="Type">The name of the type for reflection, such as Shop.Order+Line.</param>
/// <param name="Name">The name for reflection, such as get_Total for a property.</param>
/// <param name="Literals">Numbers (n:5) and texts (s:abc) in either version. Behavior often changes around them.</param>
/// <param name="Reason">Why this member cannot be called with other values, or an empty text.</param>
public sealed record ChangedMethod(
    string File, int Line, string Type, string Name, IReadOnlyList<string> Parameters,
    IReadOnlyList<string> Literals, string Reason);

public static class ChangedMethodFinder
{
    private const int MaxLiterals = 20;

    private sealed record Member(ChangedMethod Method, string Code);

    public static List<ChangedMethod> Find(Dictionary<string, string> before, Dictionary<string, string> after)
    {
        var (old, now) = (Members(before), Members(after));
        var changed = new List<ChangedMethod>();
        foreach (var (key, was) in old)
        {
            if (!now.TryGetValue(key, out var member))
            {
                changed.Add(was.Method with { Line = 0, Reason = "it does not exist in this form any more" });
            }
            else if (member.Code != was.Code)
            {
                var literals = was.Method.Literals.Union(member.Method.Literals).Take(MaxLiterals);
                changed.Add(member.Method with { Literals = [.. literals] });
            }
        }
        return changed;
    }

    private static Dictionary<string, Member> Members(Dictionary<string, string> files)
    {
        var trees = files.Select(file => CSharpSyntaxTree.ParseText(file.Value, path: file.Key)).ToList();
        var compilation = CSharpCompilation.Create("Changed", trees, ProjectAnalyzer.References);
        var members = new Dictionary<string, Member>();
        foreach (var tree in trees)
        {
            var model = compilation.GetSemanticModel(tree);
            foreach (var node in tree.GetRoot().DescendantNodes())
            {
                if (Describe(node, model) is { } method)
                {
                    var code = string.Join(" ", node.DescendantTokens().Select(token => token.Text));
                    // Partial methods and files with errors can repeat a name. The first one counts.
                    members.TryAdd($"{method.File} {method.Type}.{method.Name}({string.Join(",", method.Parameters)})",
                        new Member(method, code));
                }
            }
        }
        return members;
    }

    private static ChangedMethod? Describe(SyntaxNode node, SemanticModel model)
    {
        ISymbol? symbol = node switch
        {
            BaseMethodDeclarationSyntax => model.GetDeclaredSymbol(node),
            BasePropertyDeclarationSyntax => model.GetDeclaredSymbol(node),
            VariableDeclaratorSyntax { Parent.Parent: FieldDeclarationSyntax } => model.GetDeclaredSymbol(node),
            GlobalStatementSyntax => model.GetDeclaredSymbol(node.Parent!),
            _ => null,
        };
        var method = symbol as IMethodSymbol ?? (symbol as IPropertySymbol)?.GetMethod;
        if (symbol?.ContainingType is not { } type)
        {
            return null;
        }
        var reason =
            node is GlobalStatementSyntax ? "it is the start of the program"
            : method is null or { MethodKind: MethodKind.StaticConstructor or MethodKind.Destructor }
                ? "only methods, constructors and properties with a value can be called"
            : method.IsAbstract ? "it has no code"
            : method.IsGenericMethod || IsGeneric(type) ? "it is generic"
            : "";
        return new ChangedMethod(
            node.SyntaxTree.FilePath,
            node.GetLocation().GetLineSpan().StartLinePosition.Line + 1,
            NameOf(type),
            (method ?? symbol).MetadataName,
            [.. method?.Parameters.Select(parameter => NameOf(parameter.Type)) ?? []],
            [.. Literals(node).Distinct()],
            reason);
    }

    private static bool IsGeneric(INamedTypeSymbol type) =>
        type.IsGenericType || (type.ContainingType is { } outer && IsGeneric(outer));

    private static string NameOf(INamedTypeSymbol type) =>
        type.ContainingType is { } outer ? $"{NameOf(outer)}+{type.MetadataName}"
        : type.ContainingNamespace is { IsGlobalNamespace: false } space ? $"{space.ToDisplayString()}.{type.MetadataName}"
        : type.MetadataName;

    /// <summary>Parameters only need the short name, as Type.Name gives it. It tells overloads apart.</summary>
    private static string NameOf(ITypeSymbol type) =>
        type is IArrayTypeSymbol array ? $"{NameOf(array.ElementType)}[{new string(',', array.Rank - 1)}]" : type.MetadataName;

    private static IEnumerable<string> Literals(SyntaxNode node)
    {
        foreach (var token in node.DescendantTokens())
        {
            if (token.Value is string or char && token.IsKind(SyntaxKind.StringLiteralToken) | token.IsKind(SyntaxKind.CharacterLiteralToken))
            {
                yield return $"s:{token.Value}";
            }
            else if (token.IsKind(SyntaxKind.NumericLiteralToken))
            {
                yield return $"n:{Convert.ToString(token.Value, CultureInfo.InvariantCulture)}";
            }
        }
    }
}

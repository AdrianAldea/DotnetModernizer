// Rewrites calls of extension methods into calls of the static method: list.MinBy(key) becomes
// ListExtensions.MinBy(list, key). This solves a clash with a method of the same name that a newer .NET has.
// The compiler has named the calls and the methods, so the code is only parsed here.

using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.CSharp.Syntax;

public static class OwnMethodCaller
{
    /// <param name="calls">The class with the own method for every call, such as { "A.cs:12:MinBy": "ListExtensions" }.</param>
    /// <returns>The new text of the files that changed.</returns>
    public static Dictionary<string, string> Rewrite(
        Dictionary<string, string> files, Dictionary<string, string> calls)
    {
        var changed = new Dictionary<string, string>();
        foreach (var (file, text) in files)
        {
            var root = CSharpSyntaxTree.ParseText(text).GetRoot();
            var result = new Rewriter(file, calls).Visit(root).ToFullString();
            if (result != text)
            {
                changed[file] = result;
            }
        }
        return changed;
    }

    private sealed class Rewriter(string file, Dictionary<string, string> calls) : CSharpSyntaxRewriter
    {
        public override SyntaxNode? VisitInvocationExpression(InvocationExpressionSyntax node)
        {
            // The position comes from the original node, because the inner calls may be rewritten already.
            var owner = OwnerOf(node);
            var visited = (InvocationExpressionSyntax)base.VisitInvocationExpression(node)!;
            if (owner is null || visited.Expression is not MemberAccessExpressionSyntax access)
            {
                return visited;
            }
            var list = SyntaxFactory.Argument(access.Expression.WithoutLeadingTrivia().WithTrailingTrivia(CommentsOf(access)));
            var others = visited.ArgumentList.Arguments;
            var separators = others.GetSeparators().ToList();
            var open = visited.ArgumentList.OpenParenToken;
            if (others.Count > 0)
            {
                // A line break after "(" belongs in front of the old first argument, so it moves behind the new comma.
                var space = open.HasTrailingTrivia ? open.TrailingTrivia : SyntaxFactory.TriviaList(SyntaxFactory.Space);
                separators.Insert(0, SyntaxFactory.Token(SyntaxKind.CommaToken).WithTrailingTrivia(space));
                open = open.WithTrailingTrivia();
            }
            var arguments = visited.ArgumentList
                .WithOpenParenToken(open)
                .WithArguments(SyntaxFactory.SeparatedList([list, .. others], separators));
            var method = SyntaxFactory.MemberAccessExpression(
                SyntaxKind.SimpleMemberAccessExpression, SyntaxFactory.IdentifierName(owner), access.Name);
            return SyntaxFactory.InvocationExpression(method, arguments).WithTriviaFrom(visited);
        }

        // The line break before ".MinBy" is not needed any more, unless a comment stands there.
        private static IEnumerable<SyntaxTrivia> CommentsOf(MemberAccessExpressionSyntax access)
        {
            SyntaxTrivia[] trivia =
            [
                .. access.Expression.GetTrailingTrivia(),
                .. access.OperatorToken.LeadingTrivia,
                .. access.OperatorToken.TrailingTrivia,
            ];
            return trivia.All(item => item.Kind() is SyntaxKind.WhitespaceTrivia or SyntaxKind.EndOfLineTrivia) ? [] : trivia;
        }

        // In list?.MinBy(key), the call is not a member access. A static call would need another way to handle null.
        private string? OwnerOf(InvocationExpressionSyntax node)
        {
            if (node.Expression is not MemberAccessExpressionSyntax { RawKind: (int)SyntaxKind.SimpleMemberAccessExpression } access
                || node.Ancestors().OfType<ConditionalAccessExpressionSyntax>().Any(item => item.WhenNotNull.Span.Contains(node.Span)))
            {
                return null;
            }
            var line = access.Name.GetLocation().GetLineSpan().StartLinePosition.Line + 1;
            return calls.GetValueOrDefault($"{file}:{line}:{access.Name.Identifier.Text}");
        }
    }
}

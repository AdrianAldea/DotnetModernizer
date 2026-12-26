# 23. Solve clashes with new .NET methods without a model

**Status:** accepted

**Context.** An own extension method can have the name of one that a newer .NET added, such as `MinBy` in .NET 6. The compiler then finds two methods that fit (CS0121). In [ADR 22](0022-undo-edits-that-trade-errors.md) a note explains the fix, and `devstral:24b` can apply it, but that costs one of five attempts. In the same project, the model used its last two attempts to repeat a fix for dates that was already done, and never reached the last problem.

**Decision.**
- Code solves the clash. The compiler names both methods and the line. If exactly one of them is not from .NET (`System.` or `Microsoft.`), the old version called that one. So `items.MinBy(key)` becomes `ListExtensions.MinBy(items, key)`. Roslyn rewrites the call, which keeps comments and nested calls.
- This happens after every build, also after an edit of the model, and costs no attempt. It repeats, because a project is only compiled when the ones it uses compile. The rewrite is kept only if the result improves.
- The changed methods are called with edge cases like those that a model changed ([ADR 20](0020-edge-cases-for-changed-methods.md)). The report and the web app list the change under "Updated without AI".
- A finding about dates or JSON numbers disappears once its fix is in the settings. The code that it points to does not change, so it stayed on the list and invited the same fix again.
- A repeated answer is also recognized when it asks for a package. `devstral-small-2:24b` sent the same edits with the same package five times, and was never told.

**Alternatives.** Rewriting every call of an own extension method that shares a name with .NET would also change calls that still compile.

**Consequences.** A call after `?.` still goes to the model, because a static call would need its own check for null. So does a clash between two own methods or two of .NET.

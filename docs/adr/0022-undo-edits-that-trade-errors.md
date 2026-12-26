# 22. Undo an edit that trades one error for another

**Status:** accepted

**Context.** A project had its own extension method `MinBy`, and .NET 6 added one with the same name (CS0121). `devstral:24b` passed the class as an argument, `items.MinBy(System.Linq.Enumerable, ...)`, which does not compile either (CS0119). The change was kept, because the old error was gone. The next attempt started from this line and turned it back into the original one, which was kept for the same reason. So five attempts swapped the same two lines, and none was recognized as a repeat, because every one had been kept.

**Decision.**
- While the solution does not build, a change is undone if all its new errors are in lines that it added or changed, and there are not fewer errors in total. The model then sees the original line, its edit and what the edit caused.
- New errors in other lines are still progress. The compiler often reports them only after the first ones are solved.
- A note explains clashes between own extension methods and new ones in .NET, with the right way to call the own one. The lists of methods are checked on .NET 6 to 11.

**Alternatives.** Code could rewrite the call without a model, because the compiler names both methods. That needs a rule that finds the type of each call, and the note may be enough.

**Consequences.** A fix that is half right on a line and half wrong is undone too. Its text stays in the history, so the model can correct it.

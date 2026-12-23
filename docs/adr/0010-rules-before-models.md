# 10. Rules change project files, models change source code

**Status:** accepted

**Context.** Most of an upgrade is mechanical: frameworks, packages, containers, pipelines. A model can do that too, but it costs tokens, varies between runs, and project files can contain commands.

**Decision.** Tested rules make all mechanical changes. The model gets only what is left: compiler errors, different behavior and obsolete APIs. It answers with exact text replacements, which are checked before they are applied. A change that does not improve the result is undone.

**Consequences.** Simple upgrades need no model at all. A model cannot fix problems whose solution lies in a project file, except for package versions. Those problems are reported.

**Addition.** The model may also ask for a new package, because parts of .NET Framework are packages now. Rules write the entry. Only names with the prefixes `Microsoft.` and `System.` are allowed, which NuGet reserves for Microsoft (a few older packages by others kept such names), and every new package is listed for review.

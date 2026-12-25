# 17. Keep the part of a fix that builds

**Status:** accepted

**Context.** A change of the model was kept or undone as a whole. In an upgrade with `qwen3:8b`, all three attempts corrected one file and broke another one, where only an obsolete API was left to replace. So the correct edit was thrown away three times. The model was also shown the compiler errors of an undone attempt without the edits that caused them, so the line numbers pointed into text that it could not see.

**Decision.** If a change does not build and all errors are in some of the changed files, these files are taken back and the rest is built and compared once more. The rest is kept only if the result is better than before, not just as good. The model sees the edits that were undone, next to the errors they caused. Every error and finding comes with the text of its line.

Obsolete APIs are shown to the model only when the code builds and behaves like the old version. The same edits are not tried twice.

An edit that does not fit its file, for example because the old text is not there, leaves out only that file. A package that may not be added is left out alone. An edit that is not allowed, such as one that hides a warning or changes a test, still rejects everything.

A change is not separated if it adds a file or changes a package, because the rest would contain parts that nothing uses. It is not separated either if an error is in a file that was not changed, because then it is unknown which edit caused it.

**Consequences.** Such an attempt costs a second build. Obsolete APIs need an attempt of their own, and may stay when the attempts run out. They are then reported. The web app allows five attempts for an upgrade, as the command line does. Small models make progress in steps. Whether an edit is correct is still decided by comparing with the old version. The report names the files whose change was undone, and no lesson is stored from such an attempt, because its explanation also describes the part that failed.

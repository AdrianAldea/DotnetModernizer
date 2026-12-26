# 20. Call the changed methods with edge cases

**Status:** accepted

**Context.** An upgrade counted as solved when tests and program output were the same again. In `samples/net6-bookings`, `qwen3:8b` replaced a cast that overflowed by a check that returns -1. The old version returned the smallest integer. Both are negative, so the program printed "closed" either way, and nobody noticed. Tests and output only show the values that somebody thought of.

**Decision.** When tests and output are right again, every method that the model changed is called with up to 400 made-up arguments, on the old and on the new version. Roslyn finds the changed methods. A small C# program, `probe/Probe.cs`, makes up the arguments from the types: zero, negative and very large numbers, NaN, empty and missing texts, empty lists, and the numbers and texts in the code of the method, together with their neighbors. It calls the method by reflection and prints the result, the type of an exception, changed objects and console output. The old version runs twice, and what changes with every run does not count. No model takes part, and the new code runs in the same container as before (ADR 1, 9 and 11).

A difference is a problem of its own kind:

- The model gets it as its last task, after errors, changed behavior and obsolete APIs. Some differences cannot be removed, and they must not use up the attempts for the rest. After the normal attempts it gets two more, only for edge cases, because they are found late. For these cases it also sees the original file, and the notes about the breaking changes that were in it.
- A change that removes a warning but adds a difference is undone.
- It does not make the upgrade "incomplete". Code cannot know whether a weight can ever be NaN, so a person decides. The first sentence of the report names the difference, and the web app does not show the result in green.
- No lesson is stored from a change in such a file.

**Alternatives.** Asking the model for test inputs would find cases with more meaning, but it would test the model with its own blind spots. Checking all methods with a known breaking change, also unchanged ones, would report every cast in the solution. They stay in the list of places to check by hand.

The first version had no extra attempts. In three runs with `qwen3:8b`, the check found differences in two. One run had no attempt left for them. In the other one, the model corrected around its own wrong line, which it kept, because it did not see the original code. With the original code, it removed all differences in two of three runs of `samples/net6-bookings`, within the normal attempts. In two runs of `samples/net6-warehouse`, the extra attempts did not help, because the model did not know the name of a JSON option. A note names it now, and the notes about replaced code are no longer lost once that code is gone. After that, one of two runs had a single difference left, and the other one did not build.

**Consequences.** Every attempt that reaches this point costs three more small builds, about 25 seconds in the sample. The recorded fixes of `samples/net6-warehouse` were written by hand and counted as correct, but could not clone a product whose weight is NaN. The sample has one more recorded answer for that now.

Not every method can be called. Generic methods, the start of a program, and methods that need a type such as `HttpClient` are left out, and the report names each one with the reason. An equal result in all cases is evidence, not proof.

# 14. Generate the harness from a list of inputs

**Status:** accepted

**Context.** A behavior check needed a hand-written C# harness for every file, only to call one method with a few inputs. A person who tests pricing should write prices, not a parser for a cases file.

**Decision.** A cases file can hold one C# expression to call and, per case, the C# expressions for its variables. Code, not a model, turns it into the harness (ADR 1). Everything after that stays the same: both versions run in separate containers, and the legacy output becomes the expected value of the xUnit tests (ADR 5). Results are compared as JSON, so `1.5` and `1.50` stay different. A hand-written harness still works, for checks that need more than one call. The legacy code runs twice, and a check whose answers change is an error.

An earlier version put the recorded values into the test class and ran it in the sandbox. It needed a custom image with xUnit, and the expected values were in the same container as the migrated code, which could then read them.

**Consequences.** The common case needs no C# program. A generated harness sees the returned value or the type of the exception, but not changed arguments, console output or exception messages. The second legacy run costs a container, but it runs at the same time as the first.

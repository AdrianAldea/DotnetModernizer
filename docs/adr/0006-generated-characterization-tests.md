# 6. Generate xUnit tests from what the legacy code does

**Status:** accepted

**Context.** A behavior check needed a hand-written C# harness for every file. It compared printed lines and left nothing behind that a team could keep.

**Decision.** A person writes only the inputs. The legacy code supplies the expected values, and code, not a model, writes the xUnit tests (ADR 1). The tests must first pass on the legacy code; only then may they judge the migrated file. Results are compared as JSON, so `1.5` and `1.50` stay different, as they were in the harness. The sandbox image is built from `sandbox/Dockerfile`, because containers have no network to download xUnit.

**Consequences.** Accepted files are delivered with tests. Setup needs one `docker build`. The sample takes 2 to 4 seconds longer (17 before, 20 to 21 after), because this changes the order in ADR 5: recording must finish before the tests can start. The tests are only as good as the listed inputs; a model could suggest more of them later. The expected values are now in the same container as the migrated code. Code written to cheat could read them or forge the report, which the comparison of two separate outputs made harder. The model does not see the tests, but a person should still read the code.

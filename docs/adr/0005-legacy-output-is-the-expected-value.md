# 5. Take expected values from the legacy code

**Status:** accepted

**Context.** A model could write the xUnit tests, but it would also invent the expected values, and could repeat the same mistake in code and test.

**Decision.** People write the inputs. The legacy code produces the expected output. The generated xUnit tests compare the migrated code with that recording.

**Consequences.** Tests stay useful after the legacy code is gone. They preserve legacy bugs on purpose. They cover only the inputs someone thought of, so generating more inputs is a good later task for a model.

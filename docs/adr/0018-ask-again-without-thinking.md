# 18. Ask a local model again without thinking

**Status:** accepted

**Context.** Models such as `qwen3` think before they answer, and the thoughts count toward the length limit of an answer. With `qwen3:8b`, 8 of 15 attempts to upgrade one small project ended at that limit. When the limit is reached while the model still thinks, Ollama returns an empty answer, and the attempt is lost.

**Decision.** If an answer from Ollama stops at the limit and is empty, the same question is asked once more with thinking turned off. An answer that stops in the middle of its JSON is not asked again, because thinking was not the cause.

**Alternatives.** Turning thinking off for every call is faster, but takes away what helps with difficult problems. A higher limit needs more memory, and does not help a model that thinks in circles.

**Consequences.** Such an attempt costs a second call. The report counts both. Models that cannot think behave as before.

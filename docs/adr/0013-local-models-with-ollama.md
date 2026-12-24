# 13. Support local models with Ollama

**Status:** accepted

**Context.** A live run with a hosted model needs a key and costs money. Ollama runs models on the developer's own PC. Local models are smaller, so they more often return broken or incomplete answers. Ollama also has a small default context, and older versions cut a prompt that is too long without an error.

**Decision.** `--model ollama:<name>` sets the context to 16,384 tokens, limits one answer to half of that, sets the temperature to 0, and checks that the model exists before the run starts. A call that fills the context is rejected, because the model may not have seen the whole prompt. An answer that is cut off or is not the requested JSON counts as a failed attempt, for every provider. The report shows model calls, tokens and seconds.

**Consequences.** One bad answer no longer stops a run, and it lowers the pass rate as it should. A larger context needs more GPU memory, so `OLLAMA_CONTEXT_LENGTH` can change it. Temperature 0 makes runs easier to compare, but not fully repeatable.

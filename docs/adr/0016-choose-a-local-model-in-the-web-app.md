# 16. Choose a local model in the web app

**Status:** accepted

**Context.** The model of the web app came from the command line only. Without `--model`, the app reported problems in the user's own projects but did not fix them, and connecting a model needed a restart. The app has no login, so whatever the page can choose, anybody who reaches the page can choose.

**Decision.** The page offers the models that are stored in the user's Ollama, and the server checks the choice against the same list. Models that Ollama runs in its cloud and models that only create embeddings are left out. The choice is kept in `.modernizer/web/model.json` and is used for new runs. A live model on the command line wins at the start. With `--sandbox local`, the page cannot choose a model, because that combination needs `--allow-unsafe-execution`.

**Alternatives.** A text field for any `provider:model` would also reach hosted models. Then one click could cost money or send source code to a provider, so these stay on the command line.

**Consequences.** A run keeps the model that it started with, also when the choice changes later. If Ollama is not running, the page says so and keeps the choice. Ollama's list does not mark cloud models clearly, so they are recognized by their size: they are stored as a short description without weights. If `OLLAMA_HOST` names another computer, "local" means that computer.

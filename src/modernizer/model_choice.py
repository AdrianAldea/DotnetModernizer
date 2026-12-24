"""The AI model for new runs of the web app: the one from the command line, or a local one chosen in the page.

The page can only choose models that are stored in the user's own Ollama. A choice can therefore never cost
money, or send code to a provider that the user did not name on the command line.
"""

import json
from pathlib import Path

_PREFIX = "ollama:"
_SMALLEST_MODEL = 1_000_000  # bytes. Ollama's cloud models are listed too, but only as a short description
_SECONDS = 5  # Ollama answers from memory and disk, so a longer wait means that something is wrong


def installed_models() -> list[str]:
    """The models in Ollama that can write code, as names for `--model`. Raise ValueError if there is no answer."""
    try:
        import httpx  # a dependency of ollama
        import ollama
    except ImportError as error:
        raise ValueError("Local models need an extra: uv sync --extra web --extra ollama") from error
    client = ollama.Client(timeout=_SECONDS)  # reads OLLAMA_HOST, like the client that the runs use
    try:
        stored = [model.model for model in client.list().models if (model.size or 0) >= _SMALLEST_MODEL]
        return sorted(_PREFIX + name for name in stored if _writes_text(client.show(name).capabilities))
    except (ConnectionError, httpx.HTTPError, ollama.ResponseError) as error:
        raise ValueError(f"Ollama does not answer: {error}") from error


def _writes_text(capabilities: list[str] | None) -> bool:
    """Embedding models cannot answer. Older versions of Ollama do not tell what a model can do."""
    return not capabilities or "completion" in capabilities


class ModelChoice:
    def __init__(self, default: str, sandbox: str, saved: Path) -> None:
        self.default = default
        self._saved = saved
        # A live model with the local sandbox needs --allow-unsafe-execution, which the page must not replace.
        self._is_locked = sandbox == "local" and default == "replay"
        # A live model on the command line is newer than the last choice in the page.
        self.current = self._read() if default == "replay" and not self._is_locked else default

    def describe(self) -> dict:
        """What the page shows. `problem` tells why there are no local models."""
        installed, problem = [], ""
        try:
            installed = self._available()
        except ValueError as error:
            problem = str(error)
        return {"current": self.current, "default": self.default, "installed": installed, "problem": problem}

    def choose(self, name: str) -> None:
        """Use the model for new runs. Raise ValueError if the page may not choose it."""
        if name != self.default and name not in self._available():
            raise ValueError(f"{name.removeprefix(_PREFIX)} is not a local model in Ollama.")
        self._write(name)
        self.current = name

    def _available(self) -> list[str]:
        if self._is_locked:
            raise ValueError("Restart the server with --sandbox docker to use a local model.")
        return installed_models()

    def _read(self) -> str:
        return json.loads(self._saved.read_text("utf-8")) if self._saved.exists() else self.default

    def _write(self, name: str) -> None:
        self._saved.parent.mkdir(parents=True, exist_ok=True)
        self._saved.write_text(json.dumps(name), "utf-8")

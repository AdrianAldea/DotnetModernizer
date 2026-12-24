"""The model for new runs of the web app. A small HTTP server stands in for Ollama."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

pytest.importorskip("ollama")

from modernizer.model_choice import ModelChoice, installed_models

GIGABYTES = 5_000_000_000
STORED = {
    "qwen3:8b": (GIGABYTES, ["completion", "tools"]),
    "older:7b": (GIGABYTES, None),
    "nomic-embed-text:latest": (GIGABYTES, ["embedding"]),
    "gpt-oss:120b-cloud": (384, ["completion"]),
}


@pytest.fixture
def ollama(monkeypatch):
    """Ollama with the models in STORED."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # /api/tags
            self.answer({"models": [{"model": name, "size": size} for name, (size, _) in STORED.items()]})

        def do_POST(self):  # /api/show
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.answer({"model_info": {}, "capabilities": STORED[request["model"]][1]})

        def answer(self, body):
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *arguments):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("OLLAMA_HOST", f"http://127.0.0.1:{server.server_port}")
    yield
    server.shutdown()
    server.server_close()


@pytest.fixture
def no_ollama(monkeypatch):
    monkeypatch.setenv("OLLAMA_HOST", "http://127.0.0.1:9")


def test_only_local_models_that_write_text_are_offered(ollama):
    assert installed_models() == ["ollama:older:7b", "ollama:qwen3:8b"]


def test_a_choice_survives_a_restart_and_can_be_undone(ollama, tmp_path):
    saved = tmp_path / "web/model.json"
    choice = ModelChoice("replay", "docker", saved)
    assert choice.current == "replay"
    choice.choose("ollama:qwen3:8b")
    assert ModelChoice("replay", "docker", saved).current == "ollama:qwen3:8b"
    choice.choose("replay")
    assert ModelChoice("replay", "docker", saved).current == "replay"


@pytest.mark.parametrize(
    "name", ["anthropic:claude-sonnet-5-6", "ollama:gpt-oss:120b-cloud", "ollama:missing", "none", ""]
)
def test_the_page_cannot_choose_other_models(ollama, tmp_path, name):
    choice = ModelChoice("replay", "docker", tmp_path / "model.json")
    with pytest.raises(ValueError, match="is not a local model"):
        choice.choose(name)
    assert choice.current == "replay" and not (tmp_path / "model.json").exists()


def test_a_model_on_the_command_line_wins_over_the_last_choice(ollama, tmp_path):
    ModelChoice("replay", "docker", tmp_path / "model.json").choose("ollama:qwen3:8b")
    choice = ModelChoice("anthropic:claude-sonnet-5-6", "docker", tmp_path / "model.json")
    assert choice.current == "anthropic:claude-sonnet-5-6"
    choice.choose("ollama:qwen3:8b")
    assert choice.current == "ollama:qwen3:8b"


def test_without_ollama_the_choice_stays_and_the_reason_is_shown(no_ollama, tmp_path):
    (tmp_path / "model.json").write_text('"ollama:qwen3:8b"')
    shown = ModelChoice("replay", "docker", tmp_path / "model.json").describe()
    assert shown["current"] == "ollama:qwen3:8b" and shown["installed"] == []
    assert "Ollama does not answer" in shown["problem"]


def test_the_page_cannot_connect_a_model_to_the_local_sandbox(ollama, tmp_path):
    (tmp_path / "model.json").write_text('"ollama:qwen3:8b"')
    choice = ModelChoice("replay", "local", tmp_path / "model.json")
    assert choice.current == "replay" and "--sandbox docker" in choice.describe()["problem"]
    with pytest.raises(ValueError, match="--sandbox docker"):
        choice.choose("ollama:qwen3:8b")

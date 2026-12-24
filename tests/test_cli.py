"""The command line, up to the point where it needs the sandbox."""

import signal
import sys

import pytest

from modernizer import cli
from modernizer.models import ModelError


def modernizer(monkeypatch, *arguments) -> int:
    monkeypatch.setattr(sys, "argv", ["modernizer", *map(str, arguments)])
    with pytest.raises(SystemExit) as stopped:
        cli.main()
    return stopped.value.code


def test_missing_project_is_explained(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert modernizer(monkeypatch, "run", tmp_path) == 2
    assert "modernizer.json does not exist" in capsys.readouterr().err


def test_a_run_that_stopped_before_its_first_step_can_be_resumed(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    sample = cli.KNOWLEDGE.parent / "samples/legacy-orders"
    create = cli.create_generator

    def broken(*_):
        raise ModelError("no model")

    monkeypatch.setattr(cli, "create_generator", broken)
    assert modernizer(monkeypatch, "run", sample) == 2
    run_id = next(tmp_path.glob(".modernizer/*.json")).stem

    monkeypatch.setattr(cli, "create_generator", create)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False, raising=False)
    assert modernizer(monkeypatch, "resume", run_id) == 0
    output = capsys.readouterr().out
    assert "Migration plan" in output
    assert "Plan rejected" not in output


@pytest.mark.parametrize("interruption", [KeyboardInterrupt, EOFError])
def test_an_interrupted_run_says_how_to_continue(tmp_path, monkeypatch, capsys, interruption):
    monkeypatch.chdir(tmp_path)

    async def interrupted(*_, **__):
        raise interruption

    monkeypatch.setattr(cli, "execute", interrupted)
    assert modernizer(monkeypatch, "run", tmp_path) == 130
    assert "Run paused. Continue with: modernizer resume" in capsys.readouterr().err


def test_one_ctrl_c_pauses_the_run_at_the_question(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)

    def press_ctrl_c(_):
        signal.raise_signal(signal.SIGINT)
        pytest.fail("the question is still waiting for an answer")

    monkeypatch.setattr("builtins.input", press_ctrl_c)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    assert modernizer(monkeypatch, "run", cli.KNOWLEDGE.parent / "samples/legacy-orders") == 130
    assert "Run paused. Continue with: modernizer resume" in capsys.readouterr().err

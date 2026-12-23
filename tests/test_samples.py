"""The extra samples must keep giving the results that their descriptions promise."""

import json
import sys
from pathlib import Path

import pytest

from modernizer.cli import main

SAMPLES = Path(__file__).parents[1] / "samples"


def run(sample: str, tmp_path, monkeypatch) -> int:
    monkeypatch.chdir(tmp_path)  # the tool keeps its state in the current folder
    monkeypatch.setattr(sys, "argv", ["modernizer", "run", str(SAMPLES / sample), "--yes"])
    with pytest.raises(SystemExit) as stopped:
        main()
    return stopped.value.code


@pytest.mark.parametrize(
    ("sample", "attempts"),
    [
        ("legacy-payroll", {"PayCalculator.cs": 2, "usp_GetDepartmentHours.sql": 2}),
        ("edge-cases/hidden-instruction", {"DiscountCalculator.cs": 3}),
    ],
)
def test_wrong_answers_are_caught_and_right_ones_pass(sample, attempts, tmp_path, monkeypatch, sandbox_images):
    assert run(sample, tmp_path, monkeypatch) == 0
    results = json.loads((tmp_path / "out" / "report.json").read_text("utf-8"))["results"]
    assert {name: result["attempts"] for name, result in results.items() if result["attempts"] > 1} == attempts


@pytest.mark.parametrize(
    ("sample", "message"),
    [
        ("circular-dependency", "Invoice.cs -> Payment.cs"),
        ("misspelled-check", "names files that do not exist: TaxCalculater.cs"),
        ("old-encoding", "src/Labels.cs is not UTF-8"),
    ],
)
def test_problems_stop_the_run_with_an_explanation(sample, message, tmp_path, monkeypatch, capsys):
    assert run(f"edge-cases/{sample}", tmp_path, monkeypatch) == 2
    assert message in capsys.readouterr().err

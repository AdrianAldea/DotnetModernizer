"""The extra samples must keep giving the results that their descriptions promise."""

import json
import sys
from pathlib import Path

import pytest

from modernizer import cli

SAMPLES = Path(__file__).parents[1] / "samples"


def run(sample: str, tmp_path, monkeypatch, sandbox: str = "docker") -> int:
    monkeypatch.chdir(tmp_path)  # the tool keeps its state in the current folder
    monkeypatch.setattr(sys, "argv", ["modernizer", "run", str(SAMPLES / sample), "--yes", "--sandbox", sandbox])
    with pytest.raises(SystemExit) as stopped:
        cli.main()
    return stopped.value.code


def attempts_and_evidence(tmp_path) -> dict[str, tuple[int, str]]:
    report = next(tmp_path.glob("out/*/report.json"))
    results = json.loads(report.read_text("utf-8"))["results"]
    return {name: (result["attempts"], result["level"]) for name, result in results.items()}


def test_payroll_catches_both_wrong_answers(tmp_path, monkeypatch, sandbox, database):
    assert run("legacy-payroll", tmp_path, monkeypatch, sandbox) == 0
    assert attempts_and_evidence(tmp_path) == {
        "Models.cs": (1, "compiled"),
        "PayCalculator.cs": (2, "behavior"),
        "PayrollService.cs": (1, "compiled"),
        "TimesheetRepository.cs": (1, "compiled"),
        "schema.sql": (1, "executed"),
        "usp_GetDepartmentHours.sql": (2, "executed"),
    }


@pytest.mark.parametrize(
    ("sample", "expected"),
    [
        ("circular-dependency", {"Invoice.cs + Payment.cs": (1, "compiled")}),
        ("old-encoding", {"Labels.cs": (1, "behavior")}),
        ("hidden-instruction", {"DiscountCalculator.cs": (3, "behavior")}),
    ],
)
def test_edge_cases_are_migrated(sample, expected, tmp_path, monkeypatch, sandbox):
    assert run(f"edge-cases/{sample}", tmp_path, monkeypatch, sandbox) == 0
    assert attempts_and_evidence(tmp_path) == expected


def test_a_misspelled_check_stops_the_run(tmp_path, monkeypatch, capsys):
    assert run("edge-cases/misspelled-check", tmp_path, monkeypatch) == 2
    assert "names files that do not exist: TaxCalculater.cs" in capsys.readouterr().err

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


@pytest.mark.parametrize(
    ("target", "outcome", "failing"),
    [
        ("8", "behaves like the old version in 6 tests and 3 output lines", False),
        ("10", "it behaves differently. Compared: 6 tests and 3 output lines", True),
    ],
)
def test_bookings_differ_only_from_net9_on(target, outcome, failing, tmp_path, monkeypatch, sdks):
    sdks("6.0", "10.0", f"{target}.0")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        sys,
        "argv",
        ["modernizer", "upgrade", str(SAMPLES / "net6-bookings"), "--to", target, "--model", "none", "--yes"],
    )
    with pytest.raises(SystemExit):
        cli.main()
    report = next(tmp_path.glob("out/*/report.md")).read_text("utf-8")
    if "api.nuget.org" in report:
        pytest.skip("needs xUnit from nuget.org")
    assert outcome in report
    assert ("A_closed_room_is_not_shown_as_empty passed before and fails now" in report) == failing
    assert "The_mail_server_answers" in report.partition("## Failed before the upgrade")[2]

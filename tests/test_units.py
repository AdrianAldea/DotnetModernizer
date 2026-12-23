import json
from pathlib import Path

import pytest

from modernizer.characterization import Cases, identifier, xunit_tests
from modernizer.checks import check
from modernizer.knowledge import KnowledgeBase
from modernizer.models import Candidate, LiveGenerator, Reflection
from modernizer.planner import PlanError, build_plan, ready_units, upstream
from modernizer.policy import violations
from modernizer.project import Project, ProjectError
from modernizer.report import write_report
from modernizer.servers.analysis import analyze_csharp, analyze_tsql

ROOT = Path(__file__).parents[1]
SAMPLE = ROOT / "samples/legacy-orders"


def analysis(declares, references=()):
    return {"kind": "csharp", "path": "x", "declares": list(declares), "references": list(references), "risks": []}


def test_csharp_analysis_finds_dependencies_and_risks():
    result = analyze_csharp((SAMPLE / "src/OrderRepository.cs").read_text())
    assert result["declares"] == ["OrderRepository"]
    assert {"Customer", "Order"} <= set(result["references"])
    risks = {risk["id"] for risk in result["risks"]}
    assert risks == {"sqlclient", "dataset", "sql-concatenation", "configuration-manager"}


def test_tsql_analysis_ignores_comments_and_brackets():
    result = analyze_tsql("-- FROM Ghost\nCREATE PROCEDURE [dbo].[P] AS SELECT * FROM [dbo].[Orders]")
    assert result["declares"] == ["P"]
    assert result["references"] == ["Orders"]


def test_plan_orders_dependencies_first():
    analyses = {"C": analysis("C", "B"), "B": analysis("B", "A"), "A": analysis("A")}
    plan = build_plan(analyses, {name: name for name in analyses})
    assert [unit["id"] for unit in plan] == ["A", "B", "C"]
    assert upstream(plan, "C") == ["A", "B"]


def test_plan_rejects_cycles():
    analyses = {"A": analysis("A", "B"), "B": analysis("B", "A")}
    with pytest.raises(PlanError, match="depend on each other"):
        build_plan(analyses, {"A": "A", "B": "B"})


def test_failed_dependency_blocks_dependents():
    analyses = {"B": analysis("B", "A"), "A": analysis("A"), "X": analysis("X")}
    plan = build_plan(analyses, {name: name for name in analyses})
    ready, blocked = ready_units(plan, {"A": {"status": "escalated"}})
    assert [unit["id"] for unit in ready] == ["X"]
    assert [unit["id"] for unit in blocked] == ["B"]


@pytest.mark.parametrize(
    ("kind", "code"),
    [
        ("csharp", 'var q = "SELECT * FROM t WHERE id = " + id;'),
        ("csharp", 'var q = $"SELECT * FROM t WHERE id = {id}";'),
        ("csharp", 'var q = "select * from t where id = " + id;'),
        ("csharp", 'var q = $@"SELECT * FROM t WHERE id = {id}";'),
        ("csharp", "using System.Data.SqlClient;"),
        ("csharp", 'Process.Start("sh");'),
        ("sql", "SELECT 1;\nGO\n"),
        ("sql", "\\! rm -rf /"),
        ("sql", "COPY t TO PROGRAM 'sh';"),
        ("sql", "  "),
    ],
)
def test_policy_rejects(kind, code):
    assert violations(kind, code)


def test_policy_accepts_final_recorded_answers():
    for folder in (SAMPLE / "replay").iterdir():
        final = sorted(folder.glob("attempt-*.txt"))[-1]
        assert violations("sql" if folder.suffix == ".sql" else "csharp", final.read_text()) == []


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("HttpContext.Current from System.Web", "httpcontext"),
        ("Math.Round midpoint", "rounding"),
        ("Stored procedure returning rows", "stored-procedures"),
        ("DESC order returned NULL first", "null-ordering"),
        ("SqlConnection DataSet", "data-access"),
    ],
)
def test_retrieval_finds_the_right_note(tmp_path, query, expected):
    knowledge = KnowledgeBase(ROOT / "knowledge", tmp_path / "lessons.jsonl")
    assert knowledge.search(query)[0].source == expected


def test_lessons_survive_a_restart_without_duplicates(tmp_path):
    file = tmp_path / "lessons.jsonl"
    for _ in range(2):
        KnowledgeBase(ROOT / "knowledge", file).remember("A.cs", "Frobnicate needs a widget")
    assert len(file.read_text().splitlines()) == 1
    assert KnowledgeBase(ROOT / "knowledge", file).search("frobnicate")[0].source == "lesson:A.cs"


async def test_live_generator_sends_the_request_as_data():
    class Model:
        def __init__(self, schema=None):
            self.schema = schema

        def with_structured_output(self, schema, method):
            return Model(schema)

        async def ainvoke(self, messages):
            assert json.loads(messages[1][1])["unit"]["kind"] == "sql"
            return Candidate(code="SELECT 1;") if self.schema is Candidate else Reflection(lesson="Because")

    generator = LiveGenerator(Model(), "Orders")
    request = {"unit": {"kind": "sql"}}
    assert (await generator.migrate(request)).code == "SELECT 1;"
    assert await generator.reflect(request) == "Because"


def test_policy_allows_ordinary_messages():
    assert violations("csharp", 'var m = "Delete " + name + $"Select {name}, then update " + "it";') == []


def test_plan_does_not_confuse_a_variable_with_a_type():
    files = {
        "Order.cs": "class Order { void F(int customer) { } }",
        "Customer.cs": "class Customer { Order Last; }",
    }
    analyses = {name: analyze_csharp(code) | {"kind": "csharp", "path": name} for name, code in files.items()}
    plan = build_plan(analyses, {name: name for name in files})
    assert [unit["id"] for unit in plan] == ["Order.cs", "Customer.cs"]


def test_plan_waits_for_every_part_of_a_partial_class():
    analyses = {"A1": analysis("A"), "A2": analysis("A"), "B": analysis("B", "A")}
    assert upstream(build_plan(analyses, {name: name for name in analyses}), "B") == ["A1", "A2"]


def test_csharp_analysis_finds_delegates():
    assert analyze_csharp("delegate void Changed(int x);")["declares"] == ["Changed"]


def test_tsql_analysis_reads_names_with_spaces():
    result = analyze_tsql("CREATE OR ALTER PROC [dbo].[Get All] AS SELECT * FROM dbo.[Order Details]; EXECUTE Other")
    assert result["declares"] == ["Get All"]
    assert result["references"] == ["Order Details", "Other"]


def make_project(root, sql=b"SELECT 1", **settings):
    (root / "sql").mkdir()
    if sql is not None:
        (root / "sql/a.sql").write_bytes(sql)
    defaults = {"name": "x", "root_namespace": "X", "csharp_dir": "src", "sql_dir": "sql"}
    (root / "modernizer.json").write_text(json.dumps(defaults | settings))
    return Project.load(root)


def test_project_rejects_a_check_for_an_unknown_file(tmp_path):
    with pytest.raises(ProjectError, match="typo.sql"):
        make_project(tmp_path, sql_checks={"typo.sql": "check.sql"})


def test_project_without_source_files_is_an_error(tmp_path):
    with pytest.raises(ProjectError, match="No .cs files"):
        make_project(tmp_path, sql=None)


def test_project_reads_utf16_and_refuses_to_guess_other_encodings(tmp_path):
    project = make_project(tmp_path, sql="SELECT 'ș'\r\nGO".encode("utf-16"))
    assert project.read("sql/a.sql") == "SELECT 'ș'\nGO"
    (tmp_path / "sql/a.sql").write_bytes("SELECT 'ş'".encode("cp1250"))
    with pytest.raises(ProjectError, match="not UTF-8"):
        project.read("sql/a.sql")


def test_report_does_not_claim_success_for_a_failed_unit(tmp_path):
    unit = {"id": "A.cs", "kind": "csharp", "target": "A.cs"}
    result = {
        "level": "behavior",
        "attempts": 1,
        "history": [],
        "details": [],
        "code": "class A;",
        "notes": "Kept a quirk",
    }
    write_report("x", "live", [unit], {"A.cs": result | {"status": "passed"}}, tmp_path)
    report = (tmp_path / "report.md").read_text()
    assert "Passes xUnit tests recorded from the legacy code" in report
    assert "Model notes: Kept a quirk" in report
    write_report("x", "live", [unit], {"A.cs": result | {"status": "escalated"}}, tmp_path)
    assert "Passes xUnit tests" not in (tmp_path / "report.md").read_text()
    assert not (tmp_path / "src/A.cs").exists(), "a file from an earlier run must not look current"


def test_csharp_analysis_survives_a_very_long_concatenation():
    concatenation = " + ".join(['"x"'] * 5000)
    assert analyze_csharp(f"class A {{ string s = {concatenation}; }}")["declares"] == ["A"]


@pytest.mark.parametrize(
    ("targets", "message"),
    [
        ({"a.sql": "b.sql"}, "same target"),
        ({"a.sql": "B.SQL"}, "same target"),  # one file on Windows
        ({"a.sql": "../a.sql"}, "plain file name"),
        ({"a.sql": ""}, "plain file name"),
    ],
)
def test_project_rejects_unusable_targets(tmp_path, targets, message):
    make_project(tmp_path)
    (tmp_path / "sql/b.sql").write_text("SELECT 2")
    settings = json.loads((tmp_path / "modernizer.json").read_text())
    (tmp_path / "modernizer.json").write_text(json.dumps(settings | {"sql_targets": targets}))
    with pytest.raises(ProjectError, match=message):
        Project.load(tmp_path)


@pytest.mark.parametrize(
    ("built", "recorded", "on_legacy", "on_migrated", "expected"),
    [
        (False, True, True, False, (False, "compiled", ["build"])),  # a compile error is not a behavior difference
        (False, True, True, True, (False, "compiled", ["build"])),
        (True, True, True, False, (False, "behavior", ["migrated"])),
        (True, True, True, True, (True, "behavior", ["migrated"])),
        (True, None, True, True, (None, "compiled", ["record"])),
        (True, True, False, True, (None, "compiled", ["legacy"])),  # the tests are wrong, not the candidate
    ],
)
async def test_the_verdict_names_the_evidence(built, recorded, on_legacy, on_migrated, expected):
    class Tools:
        async def call(self, server, tool, **arguments):
            if tool == "build_csharp":
                return {"ok": built, "details": ["build"]}
            if tool == "record_behavior":
                return {"ok": recorded, "details": ["record"], "observations": [["returned", "1"]] * 11}
            legacy = arguments["legacy"]
            return {"ok": on_legacy if legacy else on_migrated, "details": ["legacy" if legacy else "migrated"]}

    unit = {"id": "PricingCalculator.cs", "kind": "csharp", "target": "PricingCalculator.cs"}
    verdict = await check(Project.load(SAMPLE), Tools(), unit, "class A;", [])
    assert (verdict.ok, verdict.level, verdict.details[-1:]) == expected


def test_generated_tests_are_readable_xunit():
    cases = Cases(call="Tax.Of(amount)", cases=[{"name": 'zero "rate"', "given": {"amount": "0m"}}, {"name": "2nd"}])
    code = xunit_tests("Tax.Rules.cs", cases, [["returned", "0.00"], ["threw", "FormatException"]], ["Shop"])
    assert "public class Tax_RulesTests" in code
    assert (
        """    [Fact(DisplayName = "zero \\"rate\\"")]
    public void Zero_rate()
    {
        var amount = 0m;
        var result = Tax.Of(amount);
        Assert.Equal("0.00", JsonSerializer.Serialize<object>(result, Json));
    }
"""
        in code
    )
    assert 'Assert.Equal("FormatException", error?.GetType().Name);' in code


@pytest.mark.parametrize(("text", "name"), [("gold discount", "Gold_discount"), ("2nd", "_2nd"), ("?", "_")])
def test_case_names_become_method_names(text, name):
    assert identifier(text) == name


def test_cases_with_the_same_method_name_are_rejected():
    with pytest.raises(ValueError, match="different names: A_b"):
        Cases(call="x", cases=[{"name": "a b"}, {"name": "a-b"}])


def test_generated_tests_are_delivered_only_with_accepted_code(tmp_path):
    unit = {"id": "A.cs", "kind": "csharp", "target": "A.cs"}
    result = {"level": "behavior", "attempts": 1, "history": [], "details": [], "code": "class A;", "tests": "// tests"}
    write_report("x", "live", [unit], {"A.cs": result | {"status": "passed"}}, tmp_path)
    assert (tmp_path / "tests/ATests.cs").read_text() == "// tests"
    write_report("x", "live", [unit], {"A.cs": result | {"status": "escalated"}}, tmp_path)
    assert not (tmp_path / "tests/ATests.cs").exists()

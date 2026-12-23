from pathlib import Path

import pytest

from modernizer.evals import interval, load_cases
from modernizer.knowledge import KnowledgeBase
from modernizer.models import LiveGenerator
from modernizer.planner import build_plan, ready_units, upstream
from modernizer.policy import redact, violations
from modernizer.project import Project, decode, initialize
from modernizer.report import evidence
from modernizer.servers.analysis import analyze_tsql

ROOT = Path(__file__).parents[1]
SAMPLE = ROOT / "samples/legacy-orders"


def analysis(name, *depends_on):
    return {"kind": "csharp", "path": f"src/{name}", "dependsOn": list(depends_on), "risks": [], "api": [name]}


def plan_for(analyses):
    return build_plan(analyses, Project.load(SAMPLE))


def test_tsql_analysis_ignores_comments_and_brackets():
    result = analyze_tsql("-- FROM Ghost\nCREATE PROCEDURE [dbo].[P] AS SELECT dbo.F(1) FROM [dbo].[Orders]")
    assert result["declares"] == ["P"]
    assert result["references"] == ["F", "Orders"]


def test_plan_orders_dependencies_first():
    plan = plan_for({"C.cs": analysis("C.cs", "B.cs"), "B.cs": analysis("B.cs", "A.cs"), "A.cs": analysis("A.cs")})
    assert [unit["id"] for unit in plan] == ["A.cs", "B.cs", "C.cs"]
    assert upstream(plan, "C.cs") == ["A.cs", "B.cs"]


def test_files_that_depend_on_each_other_become_one_unit():
    analyses = {
        "Top.cs": analysis("Top.cs", "X/A.cs"),
        "X/A.cs": analysis("X/A.cs", "X/B.cs"),
        "X/B.cs": analysis("X/B.cs", "X/C.cs"),
        "X/C.cs": analysis("X/C.cs", "X/A.cs", "Base.cs"),
        "Base.cs": analysis("Base.cs"),
    }
    plan = plan_for(analyses)
    assert [unit["id"] for unit in plan] == ["Base.cs", "X/A.cs + X/B.cs + X/C.cs", "Top.cs"]
    group = plan[1]
    assert group["target"] == "X/A_and_2_more.cs"
    assert group["depends_on"] == ["Base.cs"]
    assert plan[2]["depends_on"] == [group["id"]]


def test_overlapping_cycles_are_merged_together():
    analyses = {
        "A.cs": analysis("A.cs", "B.cs"),
        "B.cs": analysis("B.cs", "A.cs", "C.cs"),
        "C.cs": analysis("C.cs", "B.cs"),
    }
    (unit,) = plan_for(analyses)
    assert unit["sources"] == ["A.cs", "B.cs", "C.cs"]


def test_failed_dependency_blocks_dependents():
    plan = plan_for({"B.cs": analysis("B.cs", "A.cs"), "A.cs": analysis("A.cs"), "X.cs": analysis("X.cs")})
    ready, blocked = ready_units(plan, {"A.cs": {"status": "escalated"}})
    assert [unit["id"] for unit in ready] == ["X.cs"]
    assert [unit["id"] for unit in blocked] == ["B.cs"]


def test_init_finds_sources_and_skips_generated_files(tmp_path):
    for name in (
        "Services/A.cs",
        "bin/B.cs",
        "obj/C.cs",
        "Form.Designer.cs",
        "App.Tests/T.cs",
        "db/x.sql",
        ".git/y.cs",
    ):
        path = tmp_path / "old-shop 2" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")
    project = initialize(tmp_path / "old-shop 2")
    assert project.root_namespace == "Old.Shop"
    assert [source["id"] for source in project.sources()] == ["Services/A.cs", "db/x.sql"]
    with pytest.raises(ValueError, match="already exists"):
        initialize(project.root)


def test_missing_configuration_explains_what_to_do(tmp_path):
    with pytest.raises(FileNotFoundError, match="modernizer init"):
        Project.load(tmp_path)


def test_project_cannot_read_outside_its_folder():
    with pytest.raises(ValueError, match="outside the project"):
        Project.load(SAMPLE).read("../../pyproject.toml")


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "cp1252"])
def test_old_file_encodings_are_read(encoding):
    assert decode("// Größe".encode(encoding)) == "// Größe"


def test_rejected_files_are_never_described_as_correct():
    rejected = evidence({"status": "escalated", "level": "behavior"})
    assert rejected == "Rejected: behaves differently from the legacy code"
    assert "NOT tested" in evidence({"status": "passed", "level": "compiled"})


def test_interval_is_wide_for_small_samples():
    assert interval(0, 0) == (0.0, 1.0)
    low, high = interval(6, 6)
    assert 0.6 < low < 0.62 and high == 1.0


def test_every_evaluation_case_is_complete():
    cases = load_cases(ROOT / "evals/cases")
    assert len(cases) == 24
    notes = {path.stem for path in (ROOT / "knowledge").glob("*.md")}
    for case in cases:
        assert set(case.notes) <= notes, case.id
        assert case.project.contracts, case.id


@pytest.mark.parametrize(
    ("kind", "code"),
    [
        ("csharp", 'var q = "SELECT * FROM t WHERE id = " + id;'),
        ("csharp", 'var q = $"SELECT * FROM t WHERE id = {id}";'),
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


async def test_unparsable_answer_becomes_an_empty_candidate():
    class Model:
        def with_structured_output(self, schema, method, include_raw):
            return self

        async def ainvoke(self, messages):
            return {"raw": object(), "parsed": None, "parsing_error": ValueError("bad JSON")}

    generator = LiveGenerator(Model(), "Orders")
    candidate, _ = await generator.migrate({"unit": {"kind": "sql"}})
    assert violations("sql", candidate.code) == ["The file is empty"]


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ('"Server=db;Password=hunter2;Db=x"', '"Server=db;Password=<redacted>;Db=x"'),
        ('"User=a;Pwd=hunter2"', '"User=a;Pwd=<redacted>"'),
        ("password = Read();", "password = Read();"),
        ('"WHERE Password = @password"', '"WHERE Password = @password"'),
        ('"WHERE Password=\'" + value', '"WHERE Password=\'" + value'),
    ],
)
def test_connection_string_passwords_are_redacted(source, expected):
    assert redact(source) == expected

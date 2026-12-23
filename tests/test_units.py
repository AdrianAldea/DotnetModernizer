import json
from pathlib import Path

import pytest

from modernizer.knowledge import KnowledgeBase
from modernizer.models import Candidate, LiveGenerator, Reflection
from modernizer.planner import PlanError, build_plan, ready_units, upstream
from modernizer.policy import violations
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

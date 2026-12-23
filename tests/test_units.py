import json
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage

from modernizer.checks import check
from modernizer.graph import build_unit_graph
from modernizer.knowledge import KnowledgeBase
from modernizer.models import AnswerError, Candidate, LiveGenerator, ModelError, Reflection, create_generator
from modernizer.planner import PlanError, build_plan, ready_units, upstream
from modernizer.policy import violations
from modernizer.project import Project, ProjectError
from modernizer.report import metrics, write_report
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


class FakeModel:
    """Stands in for a LangChain chat model and gives the same reply to every call."""

    def __init__(self, parsed, input_tokens=100, output_tokens=20, **metadata):
        usage = {"input_tokens": input_tokens, "output_tokens": output_tokens, "total_tokens": 0}
        raw = AIMessage(content="", usage_metadata=usage, response_metadata=metadata)
        self.reply = {"raw": raw, "parsed": parsed, "parsing_error": None}
        self.messages = []

    def with_structured_output(self, schema, method, include_raw):
        assert method == "json_schema" and include_raw
        return self

    async def ainvoke(self, messages):
        self.messages = messages
        return self.reply


async def test_live_generator_sends_the_request_as_data_and_reports_usage():
    request = {"unit": {"kind": "sql"}}
    model = FakeModel(Candidate(code="SELECT 1;"))
    candidate, usage = await LiveGenerator(model, "Orders").migrate(request)
    assert candidate.code == "SELECT 1;"
    assert (usage["input_tokens"], usage["output_tokens"]) == (100, 20)
    assert json.loads(model.messages[1][1]) == request

    lesson, _ = await LiveGenerator(FakeModel(Reflection(lesson="Because")), "Orders").reflect(request)
    assert lesson == "Because"


@pytest.mark.parametrize(
    ("model", "message"),
    [
        (FakeModel(None), "not the requested JSON"),
        (FakeModel(None, done_reason="length"), "cut off"),
        (FakeModel(None, stop_reason="max_tokens"), "cut off"),
        (FakeModel(Candidate(code="SELECT 1;"), input_tokens=990), "did not fit in the context of 1000 tokens"),
    ],
)
async def test_an_unusable_answer_is_an_error_that_keeps_its_usage(model, message):
    with pytest.raises(AnswerError, match=message) as raised:
        await LiveGenerator(model, "Orders", context=1000).migrate({"unit": {"kind": "sql"}})
    assert raised.value.usage["output_tokens"] == 20


async def test_a_prompt_that_ollama_refuses_as_too_long_is_an_unusable_answer():
    class Refusing(FakeModel):
        async def ainvoke(self, messages):
            raise RuntimeError("request (3016 tokens) exceeds the available context size (1024 tokens)")

    with pytest.raises(AnswerError, match="OLLAMA_CONTEXT_LENGTH"):
        await LiveGenerator(Refusing(None), "Orders", context=1024).migrate({"unit": {"kind": "sql"}})


async def test_an_unusable_answer_is_a_failed_attempt_and_not_a_crash(tmp_path):
    class Generator:
        async def migrate(self, request):
            raise AnswerError("not the requested JSON", {"seconds": 2.0, "input_tokens": 10, "output_tokens": 5})

    project = make_project(tmp_path)
    graph = build_unit_graph(project, None, Generator(), KnowledgeBase(tmp_path, tmp_path / "lessons"), 2)
    unit = {"id": "a.sql", "kind": "sql", "path": "sql/a.sql", "target": "a.sql", "risks": [], "depends_on": []}
    results = (await graph.ainvoke({"unit": unit, "dependencies": {}}))["results"]
    result = results["a.sql"]
    assert (result["status"], result["level"], result["attempts"]) == ("escalated", "answer", 2)
    assert len(result["history"]) == 2
    summary = metrics(results)
    assert (summary["model_calls"], summary["input_tokens"], summary["model_seconds"]) == (2, 20, 4.0)


@pytest.mark.parametrize("value", ["0", "-1", "lots"])
def test_a_wrong_ollama_context_is_explained(tmp_path, monkeypatch, value):
    pytest.importorskip("langchain_ollama")
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH", value)
    with pytest.raises(ModelError, match="must be a positive number"):
        create_generator("ollama:any", tmp_path, "Orders")


def test_ollama_answers_have_a_length_limit(tmp_path, monkeypatch):
    pytest.importorskip("langchain_ollama")
    options = {}

    def init_chat_model(name, **settings):
        options.update(settings)
        return FakeModel(None)

    monkeypatch.setattr("langchain.chat_models.init_chat_model", init_chat_model)
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH", "8000")
    create_generator("ollama:any", tmp_path, "Orders")
    assert (options["num_ctx"], options["num_predict"]) == (8000, 4000)


def test_an_unreachable_ollama_is_explained(tmp_path, monkeypatch):
    pytest.importorskip("langchain_ollama")
    monkeypatch.setenv("OLLAMA_HOST", "http://127.0.0.1:9")
    with pytest.raises(ModelError, match="Ollama cannot use 'any'"):
        create_generator("ollama:any", tmp_path, "Orders")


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
    assert "Same output as the legacy code" in report
    assert "Model notes: Kept a quirk" in report
    write_report("x", "live", [unit], {"A.cs": result | {"status": "escalated"}}, tmp_path)
    assert "Same output as the legacy code" not in (tmp_path / "report.md").read_text()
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
    ("built", "compared", "expected"),
    [
        (False, False, (False, "compiled", ["build"])),  # a compile error is not a behavior difference
        (False, True, (False, "compiled", ["build"])),
        (True, False, (False, "behavior", ["compare"])),
        (True, None, (None, "compiled", ["compare"])),
        (True, True, (True, "behavior", ["compare"])),
    ],
)
async def test_the_verdict_names_the_evidence(built, compared, expected):
    class Tools:
        async def call(self, server, tool, **arguments):
            if tool == "build_csharp":
                return {"ok": built, "details": ["build"]}
            return {"ok": compared, "details": ["compare"]}

    unit = {"id": "PricingCalculator.cs", "kind": "csharp", "target": "PricingCalculator.cs"}
    assert await check(Project.load(SAMPLE), Tools(), unit, "class A;", []) == expected

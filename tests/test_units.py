import json
import signal
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from modernizer import cli
from modernizer.characterization import Cases, write_harness
from modernizer.evals import interval, load_cases
from modernizer.graph import build_graph, build_unit_graph
from modernizer.knowledge import KnowledgeBase
from modernizer.models import AnswerError, Candidate, LiveGenerator, Reflection, Usage, create_model
from modernizer.planner import build_plan, ready_units, upstream
from modernizer.policy import redact, violations
from modernizer.project import Project, decode, initialize
from modernizer.report import evidence, metrics
from modernizer.runs import RunStore, Settings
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


def test_tsql_analysis_reads_names_with_spaces():
    result = analyze_tsql("CREATE OR ALTER PROC [dbo].[Get All] AS SELECT * FROM dbo.[Order Details]; EXECUTE Other")
    assert result["declares"] == ["Get All"]
    assert result["references"] == ["Order Details", "Other"]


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


def configure(root, text=None, **settings):
    (root / "a.sql").write_text("SELECT 1")
    (root / "b.sql").write_text("SELECT 2")
    config = json.dumps({"name": "x", "root_namespace": "X"} | settings) if text is None else text
    (root / "modernizer.json").write_text(config, "utf-8-sig")  # Windows editors may add a BOM
    return Project.load(root)


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"sql_checks": {"typo.sql": "check.sql"}}, "typo.sql"),
        ({"sql_targets": {"a.sql": "b.sql"}}, "same target"),
        ({"sql_targets": {"a.sql": "B.SQL"}}, "same target"),  # one file on Windows
        ({"sql_targets": {"a.sql": "../a.sql"}}, "below the output folder"),
        ({"sql_targets": {"a.sql": "C:\\a.sql"}}, "below the output folder"),
        ({"sql_targets": {"a.sql": ""}}, "below the output folder"),
        ({"text": "{"}, "is not valid"),
    ],
)
def test_configuration_mistakes_are_errors(tmp_path, settings, message):
    with pytest.raises(ValueError, match=message):
        configure(tmp_path, **settings)


@pytest.mark.parametrize(
    ("cases", "message"),
    [
        ({"call": "x", "cases": []}, "at least 1 item"),
        ({"call": "x", "cases": [{"name": "a"}, {"name": "a"}]}, "different names: a"),
        ({"call": "x", "cases": [{"name": "a\nb"}]}, "match pattern"),
        ({"call": "x", "cases": [{"name": "a", "input": {}}]}, "Extra inputs"),
    ],
)
def test_mistakes_in_a_cases_file_are_found_at_the_start(tmp_path, cases, message):
    (tmp_path / "cases.json").write_text(json.dumps(cases))
    with pytest.raises(ValueError, match=message):
        configure(tmp_path, behavior_checks={"a.sql": {"cases": "cases.json", "legacy_files": []}})


def test_the_generated_harness_is_readable():
    cases = Cases(call="Tax.Of(amount)", cases=[{"name": 'zero "rate"', "given": {"amount": "0m"}}])
    code = write_harness(cases, "Shop", ["Old", "Old.Rules"])
    assert "#if LEGACY\nusing Old;\nusing Old.Rules;\n#else\nusing Shop;\n#endif" in code
    assert (
        """        {
            var amount = 0m;
            yield return "zero \\"rate\\" => " + Observe(() => (object)(Tax.Of(amount)));
        }
"""
        in code
    )


def test_valid_configuration_loads(tmp_path):
    assert configure(tmp_path, sql_targets={"a.sql": "views/a.sql"}).target(["a.sql"]) == "views/a.sql"


def test_lessons_from_recorded_answers_stay_away_from_live_models(tmp_path):
    store = RunStore(tmp_path)
    files = {
        store.lessons(Settings(kind=kind, project=tmp_path, out=tmp_path, model=model))
        for kind in ("migration", "upgrade")
        for model in ("replay", "anthropic:x")
    }
    assert len(files) == 4


@pytest.mark.parametrize("interruption", [KeyboardInterrupt, EOFError])
def test_an_interrupted_run_says_how_to_continue(capsys, interruption):
    async def interrupted():
        raise interruption

    with pytest.raises(SystemExit) as stopped:
        cli._finish(interrupted(), "\nContinue with: modernizer resume abc")
    assert stopped.value.code == 130
    assert "modernizer resume abc" in capsys.readouterr().err


def test_one_ctrl_c_is_enough_at_the_approval_question(monkeypatch, capsys):
    def press_ctrl_c(_):
        signal.raise_signal(signal.SIGINT)
        pytest.fail("the question is still waiting for an answer")

    async def ask():
        cli._ask_for_approval()

    monkeypatch.setattr("builtins.input", press_ctrl_c)
    with pytest.raises(SystemExit) as stopped:
        cli._finish(ask(), "")
    assert stopped.value.code == 130


async def test_broken_setup_is_not_blamed_on_the_candidate():
    class Tools:
        async def call(self, server, tool, **arguments):
            return {"ok": False, "details": ["setup failed: x"], "stage": "setup"}

    class Generator:
        async def migrate(self, request):
            return Candidate(code="SELECT 1;"), Usage()

    unit = {"id": "schema.sql", "kind": "sql", "sources": ["schema.sql"], "paths": ["sql/schema.sql"]}
    unit |= {"target": "schema.sql", "risks": []}
    graph = build_unit_graph(Project.load(SAMPLE), Tools(), Generator(), KnowledgeBase(ROOT / "knowledge", None), 3)
    state = await graph.ainvoke({"unit": unit, "dependencies": {}})
    assert state["results"]["schema.sql"]["status"] == "needs_review"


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
        ("csharp", 'var q = "select * from t where id = " + id;'),
        ("csharp", 'var q = $@"SELECT * FROM t WHERE id = {id}";'),
        ("csharp", 'var q = "SELECT * FROM t " + "WHERE id = " + id;'),
        ("csharp", 'var q = "SELECT * FROM t " + $"WHERE id = {id}";'),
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


def test_policy_allows_ordinary_messages():
    assert violations("csharp", 'var m = "Delete " + name + $"Select {name}, then update " + "it";') == []


def test_policy_allows_sql_that_is_split_over_several_lines():
    assert violations("csharp", 'var q = "INSERT INTO t (a) " +\n    "VALUES (@a) " +\n    @"RETURNING id";') == []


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

    def __init__(self, parsed, context=None, input_tokens=100, **metadata):
        usage = {"input_tokens": input_tokens, "output_tokens": 20, "total_tokens": 0}
        raw = AIMessage(content="", usage_metadata=usage, response_metadata=metadata)
        self.reply = {"raw": raw, "parsed": parsed, "parsing_error": None}
        self.num_ctx = context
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
    assert (usage.calls, usage.input_tokens, usage.output_tokens) == (1, 100, 20)
    assert json.loads(model.messages[1][1]) == request

    reflection, _ = await LiveGenerator(FakeModel(Reflection(lesson="Because")), "Orders").reflect(request)
    assert reflection.lesson == "Because"


@pytest.mark.parametrize(
    ("model", "message"),
    [
        (FakeModel(None), "not the requested JSON"),
        (FakeModel(None, done_reason="length"), "cut off"),
        (FakeModel(None, stop_reason="max_tokens"), "cut off"),
        (FakeModel(Candidate(code="SELECT 1;"), 1000, input_tokens=990), "did not fit in the context of 1000 tokens"),
    ],
)
async def test_an_unusable_answer_is_an_error_that_keeps_its_usage(model, message):
    with pytest.raises(AnswerError, match=message) as raised:
        await LiveGenerator(model, "Orders").migrate({"unit": {"kind": "sql"}})
    assert raised.value.usage.output_tokens == 20


async def test_a_prompt_that_ollama_refuses_as_too_long_is_an_unusable_answer():
    class Refusing(FakeModel):
        async def ainvoke(self, messages):
            raise RuntimeError("request (3016 tokens) exceeds the available context size (1024 tokens)")

    with pytest.raises(AnswerError, match="OLLAMA_CONTEXT_LENGTH") as raised:
        await LiveGenerator(Refusing(None, 1024), "Orders").migrate({"unit": {"kind": "sql"}})
    assert raised.value.usage.calls == 1


class Thinking(FakeModel):
    """A local model that is cut off with this content. `second` answers when thinking is turned off."""

    def __init__(self, second, content="", reasoning=None):
        super().__init__(None, 1000, done_reason="length")
        self.reply["raw"].content = content
        self.second, self.reasoning = second, reasoning

    def model_copy(self, update):
        assert update == {"reasoning": False}
        return self.second


async def test_a_local_model_that_only_thinks_answers_again_without_thinking():
    request = {"unit": {"kind": "sql"}}
    model = Thinking(FakeModel(Candidate(code="SELECT 1;"), 1000))
    candidate, usage = await LiveGenerator(model, "Orders").migrate(request)
    assert candidate.code == "SELECT 1;"
    assert (usage.calls, usage.input_tokens, usage.output_tokens) == (2, 200, 40), "both calls count"


@pytest.mark.parametrize(
    ("options", "calls"),
    [({}, 2), ({"content": '{"code": "SEL'}, 1), ({"reasoning": False}, 1)],
    ids=["the second answer is cut off too", "it was already answering", "thinking is off"],
)
async def test_an_answer_that_stays_cut_off_is_an_error(options, calls):
    model = Thinking(FakeModel(None, 1000, done_reason="length"), **options)
    with pytest.raises(AnswerError, match="cut off at its length limit") as raised:
        await LiveGenerator(model, "Orders").migrate({"unit": {"kind": "sql"}})
    assert raised.value.usage.calls == calls


@pytest.mark.parametrize("file", ["a.sql", "A.cs"])
async def test_a_project_in_one_language_gets_a_plan(tmp_path, file):
    class Tools:
        async def call(self, server, tool, **arguments):
            if tool == "analyze_tsql":
                return analyze_tsql(**arguments)
            return {"": {file: {"dependsOn": [], "risks": [], "api": []}}}

    (tmp_path / file).write_text("SELECT 1")
    (tmp_path / "modernizer.json").write_text('{"name": "x", "root_namespace": "X"}')
    knowledge = KnowledgeBase(None, tmp_path / "lessons")
    graph = build_graph(Project.load(tmp_path), Tools(), None, knowledge, checkpointer=InMemorySaver())
    paused = await graph.ainvoke({}, {"configurable": {"thread_id": "test"}})
    assert [unit["id"] for unit in paused["__interrupt__"][0].value["plan"]] == [file]


async def test_an_unusable_answer_is_a_failed_attempt_and_not_a_crash(tmp_path):
    class Generator:
        async def migrate(self, request):
            raise AnswerError("not the requested JSON", Usage(calls=1, seconds=2, input_tokens=10, output_tokens=5))

    (tmp_path / "a.sql").write_text("SELECT 1")
    (tmp_path / "modernizer.json").write_text('{"name": "x", "root_namespace": "X"}')
    graph = build_unit_graph(Project.load(tmp_path), None, Generator(), KnowledgeBase(None, tmp_path / "lessons"), 2)
    unit = {"id": "a.sql", "kind": "sql", "sources": ["a.sql"], "paths": ["a.sql"], "target": "a.sql", "risks": []}
    results = (await graph.ainvoke({"unit": unit, "dependencies": {}}))["results"]
    result = results["a.sql"]
    assert (result["status"], result["level"], result["attempts"]) == ("escalated", "answer", 2)
    assert len(result["history"]) == 2
    assert evidence(result) == "The model gave no usable answer"
    summary = metrics(results)
    assert (summary["model_calls"], summary["input_tokens"], summary["model_seconds"]) == (2, 20, 4.0)


@pytest.mark.parametrize("value", ["0", "-1", "lots"])
def test_a_wrong_ollama_context_is_explained(monkeypatch, value):
    pytest.importorskip("langchain_ollama")
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH", value)
    with pytest.raises(ValueError, match="must be a positive number"):
        create_model("ollama:any")


def test_ollama_answers_have_a_length_limit(monkeypatch):
    pytest.importorskip("langchain_ollama")
    monkeypatch.setattr("langchain.chat_models.init_chat_model", lambda name, **settings: settings)
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH", "8000")
    options = create_model("ollama:any")
    assert (options["num_ctx"], options["num_predict"]) == (8000, 4000)


@pytest.mark.parametrize("command", ["run", "upgrade"])
def test_an_unreachable_ollama_is_reported_before_anything_runs(command, tmp_path, monkeypatch, capsys):
    pytest.importorskip("langchain_ollama")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OLLAMA_HOST", "http://127.0.0.1:9")
    sample = ROOT / "samples" / ("legacy-orders" if command == "run" else "net6-warehouse")
    monkeypatch.setattr("sys.argv", ["modernizer", command, str(sample), "--model", "ollama:any"])
    with pytest.raises(SystemExit):
        cli.main()
    assert "Ollama cannot use 'any'" in capsys.readouterr().err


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


@pytest.mark.parametrize(
    ("arguments", "reason"),
    [
        (["resume", "nothing"], "unknown run"),
        (["upgrade", "no-such-folder"], "is not a folder"),
        (["upgrade", ".", "--to", "7"], "Choose one of"),
        (["run", ".", "--max-attempts", "0"], "at least 1"),
        (["serve", "--model", "ollama:x", "--sandbox", "local"], "--allow-unsafe-execution"),
        (["eval", "--repeats", "0"], "at least 1"),
        (["eval", "--max-attempts", "1"], "2 or more"),
    ],
)
def test_wrong_arguments_are_explained(tmp_path, monkeypatch, capsys, arguments, reason):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.argv", ["modernizer", *arguments])
    with pytest.raises(SystemExit) as stopped:
        cli.main()
    assert stopped.value.code == 2
    assert reason in capsys.readouterr().err


def test_the_commands_for_the_patch_work_with_spaces(tmp_path, capsys):
    settings = Settings(project=tmp_path / "My Shop", out=tmp_path / "out 1")
    run = {"evidence": "", "baseline_note": "", "problems": [], "outcome": "upgraded"}
    cli._print_upgrade_result(run, settings, settings.out / "report.md")
    printed = capsys.readouterr().out
    assert f'cd "{settings.project}"\n' in printed
    assert f'git apply "{settings.out / "upgrade.patch"}"' in printed and "&&" not in printed
    assert "To use it:" in printed

    cli._print_upgrade_result(run | {"outcome": "incomplete"}, settings, settings.out / "report.md")
    printed = capsys.readouterr().out
    assert "To finish it by hand:" in printed and "To use it:" not in printed


def test_an_upgrade_gets_more_attempts_than_a_rewrite(tmp_path):
    store = RunStore(tmp_path)
    assert store.create(tmp_path, tmp_path)[1].max_attempts == 3
    assert store.create(tmp_path, tmp_path, kind="upgrade", max_attempts=None)[1].max_attempts == 5
    assert store.create(tmp_path, tmp_path, kind="upgrade", max_attempts=1)[1].max_attempts == 1


async def _second_attempt(tmp_path, answers: list) -> tuple[dict, list[dict]]:
    """Run two attempts at one SQL file. An answer is code or an error. Only `SELECT 2;` passes."""
    requests = []

    class Tools:
        async def call(self, server, tool, **arguments):
            return {"ok": arguments["candidate"] == "SELECT 2;", "details": ["wrong rows"]}

    class Generator:
        async def migrate(self, request):
            requests.append(request)
            answer = answers[len(requests) - 1]
            if isinstance(answer, Exception):
                raise answer
            return Candidate(code=answer), Usage(calls=1)

        async def reflect(self, request):
            return Reflection(lesson="Return the right rows"), Usage(calls=1)

    (tmp_path / "a.sql").write_text("SELECT 1")
    (tmp_path / "modernizer.json").write_text('{"name": "x", "root_namespace": "X"}')
    knowledge = KnowledgeBase(None, tmp_path / "lessons")
    graph = build_unit_graph(Project.load(tmp_path), Tools(), Generator(), knowledge, 2)
    unit = {"id": "a.sql", "kind": "sql", "sources": ["a.sql"], "paths": ["a.sql"], "target": "a.sql", "risks": []}
    results = (await graph.ainvoke({"unit": unit, "dependencies": {}}))["results"]
    return results["a.sql"], requests


async def test_code_that_already_failed_is_asked_for_again_without_showing_it(tmp_path):
    result, requests = await _second_attempt(tmp_path, ["SELECT 1;", "SELECT 1;\n", "SELECT 2;"])
    assert (result["status"], result["attempts"], result["usage"]["calls"]) == ("passed", 2, 4)
    assert "repeats" not in requests[1] and "SELECT 1;" in json.dumps(requests[1])
    assert requests[2]["repeats"] == 2 and "SELECT 1;" not in json.dumps(requests[2])
    assert requests[2]["history"][0]["failure"] == "wrong rows"


async def test_new_code_is_not_asked_for_again(tmp_path):
    result, requests = await _second_attempt(tmp_path, ["SELECT 1;", "SELECT 3;"])
    assert (result["status"], len(requests)) == ("escalated", 2)


async def test_both_calls_count_when_the_answer_after_a_repeat_is_unusable(tmp_path):
    answers = ["SELECT 1;", "SELECT 1;", AnswerError("cut off", Usage(calls=1))]
    result, _ = await _second_attempt(tmp_path, answers)
    assert (result["status"], result["level"], result["usage"]["calls"]) == ("escalated", "answer", 4)


async def test_a_local_generator_that_repeats_itself_gets_more_freedom():
    class Local(FakeModel):
        def model_copy(self, update):
            self.update = update
            return self

    local = Local(Candidate(code="SELECT 1;"), 1000)
    await LiveGenerator(local, "Orders").migrate({"unit": {"kind": "sql"}, "repeats": 2})
    assert local.update == {"temperature": 0.7, "seed": 2}
    assert "repeats" not in json.loads(local.messages[1][1])

    hosted = FakeModel(Candidate(code="SELECT 1;"))
    await LiveGenerator(hosted, "Orders").migrate({"unit": {"kind": "sql"}, "repeats": 2})
    assert "repeats" not in json.loads(hosted.messages[1][1])


def test_a_violation_names_the_code_that_caused_it():
    assert violations("csharp", "public ArrayList Entries { get; }") == [
        "Still uses a legacy collection or DataSet: ArrayList"
    ]

"""End-to-end tests with real MCP servers, a real compiler and, when configured, real PostgreSQL."""

import os
import subprocess
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from modernizer import cli
from modernizer.graph import build_graph
from modernizer.knowledge import KnowledgeBase
from modernizer.models import ReplayGenerator, create_generator
from modernizer.project import Project, initialize
from modernizer.report import metrics, write_report
from modernizer.servers.analysis import analyze_tsql
from modernizer.tools import Toolbox

ROOT = Path(__file__).parents[1]
PROJECT = Project.load(ROOT / "samples/legacy-orders")


@pytest.fixture
def fake(analyze):
    """Real analysis, but a sandbox that accepts everything at once. For tests of the workflow itself."""
    files = {source["id"]: PROJECT.read(source["path"]) for source in PROJECT.sources() if source["kind"] == "csharp"}
    return FakeToolbox({"": analyze(files)})


class FakeToolbox:
    def __init__(self, analysis: dict) -> None:
        self.analysis = analysis
        self.sql_ok: bool | None = True

    async def __aenter__(self):
        return self

    async def __aexit__(self, *error):
        return None

    async def call(self, server, tool, **arguments):
        if tool == "analyze_csharp":
            return self.analysis
        if tool == "analyze_tsql":
            return analyze_tsql(**arguments)
        ok = self.sql_ok if tool == "validate_sql" else True
        environment = {"mode": "fake", "dotnet": {"ok": True}, "database": {"ok": True}}
        compared = {"expected": ["x => 1"], "compiled": True} if tool == "compare_behavior" else {}
        return environment | {"ok": ok, "details": []} | compared


async def run(tmp_path, sandbox, *, approve=True, max_attempts=3, generator=None, project=PROJECT):
    knowledge = KnowledgeBase(ROOT / "knowledge", tmp_path / "lessons.jsonl")
    config = {"configurable": {"thread_id": "test"}, "recursion_limit": 200, "max_concurrency": 4}
    generator = generator or ReplayGenerator(project.root / "replay")
    async with Toolbox(sandbox) if isinstance(sandbox, str) else sandbox as tools:
        graph = build_graph(
            project, tools, generator, knowledge, max_attempts=max_attempts, checkpointer=InMemorySaver()
        )
        paused = await graph.ainvoke({}, config)
        assert not paused.get("results"), "nothing may be migrated before approval"
        return await graph.ainvoke(Command(resume=approve), config)


def report(state, out, model="replay") -> dict:
    return write_report(PROJECT, {"model": model, "sandbox": "test"}, state, out)


async def test_rejected_plan_migrates_nothing(tmp_path, fake):
    state = await run(tmp_path, fake, approve=False)
    assert state["approved"] is False
    assert not state.get("results")


async def test_reflection_repairs_the_failing_units(tmp_path, sandbox, database):
    state = await run(tmp_path, sandbox)
    summary = metrics(state["results"])
    assert (summary["passed_first_attempt"], summary["passed_after_reflection"]) == (4, 2)
    assert summary["passed"] == summary["units"] == 6
    assert state["integration"] == {"ok": True, "details": []}
    assert "60.12 | migrated" in state["results"]["PricingCalculator.cs"]["history"][0]["failure"]
    assert len((tmp_path / "lessons.jsonl").read_text().splitlines()) == 3

    out = tmp_path / "out"
    report(state, out)
    checks = out / "tests/Orders.Tests/PricingCalculatorChecks"
    assert "midpoint rounds to even => 60.12" in (checks / "legacy-output.txt").read_text().splitlines()
    assert "tests/Orders.Tests/Orders.Tests.csproj" in (out / "Orders.slnx").read_text()
    if os.environ.get("MODERNIZER_ONLINE_TESTS"):  # `dotnet test` downloads xUnit from NuGet
        check_generated_tests(out)


def check_generated_tests(out: Path) -> None:
    command = ["dotnet", "test", str(out / "Orders.slnx")]
    done = subprocess.run(command, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr

    source = out / "src/Orders/PricingCalculator.cs"
    source.write_text(source.read_text().replace("MidpointRounding.ToEven", "MidpointRounding.AwayFromZero"))
    done = subprocess.run(command, capture_output=True, text=True)
    assert done.returncode != 0, "the generated tests must catch a changed rounding rule"
    assert "60.12" in done.stdout


async def test_without_retries_failures_escalate_and_block_dependents(tmp_path, sandbox, database):
    state = await run(tmp_path, sandbox, max_attempts=1)
    results = state["results"]
    assert results["PricingCalculator.cs"]["status"] == "escalated"
    assert results["usp_GetTopOrders.sql"]["status"] == "escalated"
    assert results["OrderService.cs"]["status"] == "blocked"
    assert not (tmp_path / "lessons.jsonl").exists(), "unproven lessons must not be stored"
    report(state, tmp_path / "out")
    assert not (tmp_path / "out/src/Orders/PricingCalculator.cs").exists(), "rejected code must not be delivered"


async def test_unexecuted_sql_is_never_reported_as_passed(tmp_path, fake):
    fake.sql_ok = None
    state = await run(tmp_path, fake)
    assert state["results"]["schema.sql"]["status"] == "needs_review"
    assert state["results"]["PricingCalculator.cs"]["status"] == "passed"
    assert state["integration"]["ok"] is True


async def test_integration_finds_files_that_clash(tmp_path, sandbox):
    class Clashing(ReplayGenerator):
        async def migrate(self, request):
            if request["unit"]["id"] == "OrderService.cs":
                request = request | {"attempt": 1}  # it sees both files, so it can never compile
            candidate, usage = await super().migrate(request)
            if request["unit"]["id"] in ("OrderRepository.cs", "PricingCalculator.cs"):
                candidate.code += "\npublic interface IShared;\n"
            return candidate, usage

    state = await run(tmp_path, sandbox, generator=Clashing(PROJECT.root / "replay"))
    assert state["results"]["OrderRepository.cs"]["status"] == "passed"
    assert state["results"]["PricingCalculator.cs"]["status"] == "passed"
    assert state["integration"]["ok"] is False
    assert "IShared" in state["integration"]["details"][0]


async def test_an_ordinary_project_without_checks(tmp_path, sandbox, database):
    """Subfolders, files that need each other, an old encoding and SQL without assertions."""
    root = tmp_path / "old-shop"
    files = {
        "Domain/Customer.cs": "namespace Old { public class Customer { public Order Last; } } // Größe",
        "Domain/Order.cs": "namespace Old { public class Order { public Customer Buyer; } }",
        "Services/Greeter.cs": "namespace Old { public class Greeter { string Hi(Customer c) { return null; } } }",
        "db/items.sql": "CREATE TABLE dbo.Items (Id INT IDENTITY(1,1) PRIMARY KEY)",
        "replay/Domain/Customer.cs + Domain/Order.cs/attempt-1.txt": "namespace Old.Shop;\n"
        "public class Customer { public Order? Last; }\npublic class Order { public Customer? Buyer; }",
        "replay/Services/Greeter.cs/attempt-1.txt": "namespace Old.Shop;\n"
        "public class Greeter { public string? Hi(Customer c) => null; }",
        "replay/db/items.sql/attempt-1.txt": "CREATE TABLE items (id integer PRIMARY KEY);",
    }
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("cp1252"))
    project = initialize(root)
    state = await run(tmp_path, sandbox, project=project)

    results = state["results"]
    assert {unit: (result["status"], result["level"]) for unit, result in results.items()} == {
        "Domain/Customer.cs + Domain/Order.cs": ("passed", "compiled"),
        "Services/Greeter.cs": ("passed", "compiled"),
        "db/items.sql": ("passed", "applied"),
    }
    assert state["integration"]["ok"]
    out = tmp_path / "out"
    write_report(project, {"model": "replay", "sandbox": "test"}, state, out)
    assert (out / "src/Old.Shop/Domain/Customer_Order.cs").exists()
    assert (out / "sql/db/items.sql").exists()
    assert not (out / "tests").exists()
    assert "results were NOT tested" in (out / "report.md").read_text()


async def test_transient_api_errors_are_retried(tmp_path, fake):
    class Flaky(ReplayGenerator):
        failures = 1

        async def migrate(self, request):
            if self.failures:
                self.failures -= 1
                raise ConnectionError("rate limited")
            return await super().migrate(request)

    state = await run(tmp_path, fake, generator=Flaky(PROJECT.root / "replay"))
    assert state["results"]["Models.cs"]["attempts"] == 1, "an API error must not use up an attempt"


def recorded_answer(question: dict, schema: dict) -> dict | str:
    if "lesson" in schema["properties"]:
        return {"lesson": "Fix the reported errors."}
    if question["unit"]["id"] == "Models.cs" and question["attempt"] == 1:
        return "not json"
    folder = PROJECT.root / "replay" / question["unit"]["id"]
    recorded = folder / f"attempt-{question['attempt']}.txt"
    code = (recorded if recorded.exists() else folder / "attempt-1.txt").read_text()
    return {"code": code, "notes": "Kept the legacy behavior"}


async def test_live_generator_works_with_the_anthropic_client(tmp_path, sandbox, database, anthropic_api):
    requests = anthropic_api(recorded_answer)
    generator = create_generator("anthropic:claude-sonnet-5-6", PROJECT.root, "Orders")
    state = await run(tmp_path, sandbox, generator=generator)
    summary = report(state, tmp_path / "out", model="anthropic:claude-sonnet-5-6")
    assert summary["input_tokens"] == 100 * len(requests)
    assert summary["passed_after_reflection"] == 3
    assert state["results"]["Models.cs"]["history"][0]["failure"] == "The model's answer was not the requested JSON"
    assert "Author's notes: Kept the legacy behavior" in (tmp_path / "out/report.md").read_text()


def test_local_sandbox_needs_a_flag_for_live_models(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["modernizer", "run", ".", "--model", "openai:x", "--sandbox", "local"])
    with pytest.raises(SystemExit):
        cli.main()
    assert "--allow-unsafe-execution" in capsys.readouterr().err

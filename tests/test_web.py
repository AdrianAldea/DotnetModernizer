import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest

pytest.importorskip("fastapi")

from modernizer.catalog import Catalog
from modernizer.runs import RunStore
from modernizer.tools import Toolbox, ToolError
from modernizer.web import create_app

from .test_pipeline import fake  # noqa: F401

SAMPLE = Path(__file__).parents[1] / "samples/legacy-orders"
OPTIONS = {"model": "replay", "sandbox": "docker", "max_attempts": 3}


@asynccontextmanager
async def client(tmp_path, tools, host="localhost", project=SAMPLE, toolbox=None, root=None):
    toolbox = toolbox or (lambda sandbox, workspaces: tools)
    catalog = Catalog([project], root or tmp_path, tmp_path / "home/web/projects.json")
    app = create_app(RunStore(tmp_path / "home"), catalog, tmp_path / "out", OPTIONS, toolbox)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url=f"http://{host}") as http,
    ):
        yield http


async def until(http, run_id, *statuses, seconds=10) -> dict:
    for _ in range(seconds * 20):
        run = (await http.get(f"/api/runs/{run_id}")).json()
        if run["status"] in statuses:
            return run
        if run["status"] == "failed":
            break
        await asyncio.sleep(0.05)
    raise AssertionError(f"still {run['status']}: {run['error']}")


async def test_a_run_from_start_to_report(tmp_path, fake):  # noqa: F811
    async with client(tmp_path, fake) as http:
        run_id = (await http.post("/api/runs", json={"project": "legacy-orders"})).json()["id"]
        run = await until(http, run_id, "waiting")
        assert [unit["status"] for unit in run["units"]] == ["pending"] * 6
        assert not (tmp_path / "out").exists(), "nothing may be written before approval"

        assert (await http.post(f"/api/runs/{run_id}/decision", json={"approved": True})).status_code == 202
        run = await until(http, run_id, "finished")
        assert run["metrics"]["passed"] == 6
        assert all(unit["code"] and unit["legacy"] and unit["evidence"] for unit in run["units"])
        assert (tmp_path / "out" / run_id / "report.md").exists()

        again = await http.post(f"/api/runs/{run_id}/decision", json={"approved": True})
        assert again.status_code == 409
        overview = (await http.get("/api/overview")).json()
        assert overview["runs"][0]["status"] == "finished"
        assert overview["runs"][0]["target"] is None and overview["runs"][0]["started"]


async def test_rejecting_the_plan(tmp_path, fake):  # noqa: F811
    async with client(tmp_path, fake) as http:
        run_id = (await http.post("/api/runs", json={"project": "legacy-orders"})).json()["id"]
        await until(http, run_id, "waiting")
        await http.post(f"/api/runs/{run_id}/decision", json={"approved": False})
        await until(http, run_id, "rejected")


async def test_a_failed_run_explains_itself_and_can_continue(tmp_path, fake):  # noqa: F811
    async with client(tmp_path, fake) as http:
        call, broken = fake.call, True

        async def fails_once(server, tool, **arguments):
            if broken and tool == "analyze_csharp":
                raise ToolError("Docker is not running")
            return await call(server, tool, **arguments)

        fake.call = fails_once
        run_id = (await http.post("/api/runs", json={"project": "legacy-orders"})).json()["id"]
        run = await until(http, run_id, "failed")
        assert run["error"] == "Docker is not running"
        broken = False
        await http.post(f"/api/runs/{run_id}/continue")
        await until(http, run_id, "waiting")


async def test_an_upgrade_from_start_to_patch(tmp_path, sdks):
    sdks("6.0", "10.0")
    warehouse = SAMPLE.parent / "net6-warehouse"
    async with client(tmp_path, None, project=warehouse, toolbox=Toolbox) as http:
        overview = (await http.get("/api/overview")).json()
        expected = {"name": "net6-warehouse", "kind": "upgrade", "path": str(warehouse)}
        assert overview["projects"] == [expected]
        assert overview["targets"] == [11, 10, 9, 8] and overview["recommended"] == 10
        assert (await http.post("/api/runs", json={"project": "net6-warehouse", "target": 7})).status_code == 422
        run_id = (await http.post("/api/runs", json={"project": "net6-warehouse"})).json()["id"]
        run = await until(http, run_id, "waiting", seconds=60)
        assert len(run["assessment"]["findings"]) == 4
        assert {file["path"] for file in run["files"] if not file["by_ai"]} >= {"Dockerfile", "global.json"}
        await http.post(f"/api/runs/{run_id}/decision", json={"approved": True})
        run = await until(http, run_id, "finished", seconds=300)
        assert run["outcome"] == "upgraded"
        changed = {file["path"]: file for file in run["files"]}
        assert changed["src/Warehouse/PasswordHasher.cs"]["by_ai"]
        assert "new Rfc2898DeriveBytes" in changed["src/Warehouse/PasswordHasher.cs"]["before"]


async def test_a_person_writes_to_the_model_until_the_upgrade_is_right(tmp_path, sdks, anthropic_api, monkeypatch):
    """Question, wrong fix, right fix, and at last other code with the same result."""
    sdks("8.0", "10.0")
    project = tmp_path / "app"
    project.mkdir()
    (project / "App.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><OutputType>Exe</OutputType>'
        "<TargetFramework>net8.0</TargetFramework><ImplicitUsings>enable</ImplicitUsings></PropertyGroup></Project>"
    )
    (project / "Program.cs").write_text("Console.WriteLine((int)double.Parse(args[0]));\n")
    (project / "upgrade.json").write_text('{"checks": [{"project": "App.csproj", "args": ["1e12"]}]}')
    old, right = "(int)double.Parse(args[0])", "double.Parse(args[0]) > int.MaxValue ? int.MinValue : 1"

    def reply(text, *edit):
        edits = [{"file": "Program.cs", "old": edit[0], "new": edit[1]}] if edit else []
        return {"explanation": text, "read": [], "edits": edits, "packages": []}

    answers = [
        reply("A guess", old, "1); Console.WriteLine(1"),
        {"answer": "Because casts saturate now."},
        "no JSON",
        reply("Another guess", old, "2); Console.WriteLine(2"),
        reply("The old result", old, right),
        reply("Shorter", right, "int.MinValue"),
    ]
    questions = []

    def answer(question, schema):
        questions.append(question)
        return answers.pop(0)

    requests = anthropic_api(answer)
    monkeypatch.setitem(OPTIONS, "model", "anthropic:claude-sonnet-5-6")
    monkeypatch.setitem(OPTIONS, "max_attempts", 1)
    async with client(tmp_path, None, project=project, toolbox=Toolbox) as http:

        async def write(text, **options):
            return await http.post(f"/api/runs/{run_id}/messages", json={"text": text} | options)

        run_id = (await http.post("/api/runs", json={"project": "app"})).json()["id"]
        await until(http, run_id, "waiting", seconds=60)
        assert (await write("Hello")).status_code == 409, "there is no result to talk about yet"
        await http.post(f"/api/runs/{run_id}/decision", json={"approved": True})
        run = await until(http, run_id, "finished", seconds=120)
        assert run["outcome"] == "incomplete"
        first = Path(run["out"])

        assert (await write("  ")).status_code == 422
        assert (await write("Why is it different?", only_answer=True)).status_code == 202
        assert (await write("Hurry")).status_code == 409
        run = await until(http, run_id, "finished", seconds=60)
        assert [entry["event"] for entry in run["history"]][-2:] == ["asked", "answered"]
        assert run["outcome"] == "incomplete" and run["out"] == str(first), "an answer is no new result"

        await write('It is not working, fix it in another way. "Password=secret"')
        run = await until(http, run_id, "finished", seconds=180)
        assert run["outcome"] == "upgraded" and run["problems"] == []
        events = [(entry["attempt"], entry["event"]) for entry in run["history"]][4:]
        assert events == [
            (1, "asked"),
            (2, "proposed"),
            (3, "proposed"),
            (3, "undone"),
            (4, "proposed"),
            (4, "kept"),
        ], "an answer without JSON costs one of three attempts"
        second = Path(run["out"])
        assert second == first / "after-message-2" and "int.MinValue" in (second / "upgrade.patch").read_text()
        assert "int.MinValue" not in (first / "upgrade.patch").read_text()
        report = (second / "report.md").read_text()
        assert "> Why is it different?" in report and "Because casts saturate now." in report

        await write("Make it shorter")
        run = await until(http, run_id, "finished", seconds=120)
        assert run["history"][-1]["event"] == "kept", "the person wants other code with the same result"

    assert "message" not in questions[0] and "`message`" not in str(requests[0]["system"])
    assert questions[1]["message"] == "Why is it different?" and "You cannot change anything now" in str(
        requests[1]["system"]
    )
    assert "secret" not in questions[2]["message"]
    assert [item["from"] for item in questions[2]["earlier_conversation"]] == ["person", "you"]
    assert questions[2]["history"][0]["edits"][0]["new"].startswith("1)")
    assert "Program.cs" in questions[5]["files"], "it changed this file, although there are no problems left"


async def test_unknown_projects_runs_and_hosts_are_refused(tmp_path, fake):  # noqa: F811
    async with client(tmp_path, fake) as http:
        assert (await http.post("/api/runs", json={"project": "../../etc"})).status_code == 404
        assert (await http.get("/api/runs/..%2f..%2fsecret")).status_code == 404
        assert (await http.get("/api/runs/abcdef12")).status_code == 404
    async with client(tmp_path, fake, host="evil.example") as http:
        assert (await http.get("/api/overview")).status_code == 400


async def test_a_project_loaded_in_the_page_can_be_started_and_removed(tmp_path, fake):  # noqa: F811
    async with client(tmp_path, fake, project=SAMPLE.parent / "net6-warehouse", root=SAMPLE.parent) as http:
        listed = (await http.get("/api/folders")).json()
        assert {"name": "legacy-orders", "path": str(SAMPLE), "is_project": True} in listed["folders"]
        loaded = await http.post("/api/projects", json={"path": str(SAMPLE)})
        assert (loaded.status_code, loaded.json()) == (201, {"name": "legacy-orders"})
        run_id = (await http.post("/api/runs", json={"project": "legacy-orders"})).json()["id"]
        await until(http, run_id, "waiting")

        assert (await http.delete("/api/projects/legacy-orders")).status_code == 200
        assert (await http.get(f"/api/runs/{run_id}")).status_code == 404, "its runs are hidden with it"
        await http.post("/api/projects", json={"path": str(SAMPLE)})
        assert (await http.get(f"/api/runs/{run_id}")).json()["status"] == "waiting", "and come back with it"


async def test_a_project_with_an_active_run_cannot_be_removed(tmp_path):
    class Waits:
        async def __aenter__(self):
            await asyncio.Event().wait()

        async def __aexit__(self, *error):
            return None

    async with client(tmp_path, None, toolbox=lambda *arguments: Waits(), root=SAMPLE.parent) as http:
        other = SAMPLE.parent / "net6-warehouse"
        await http.post("/api/projects", json={"path": str(other)})
        await http.post("/api/runs", json={"project": "net6-warehouse"})
        assert (await http.delete("/api/projects/net6-warehouse")).status_code == 409
        assert (await http.post("/api/runs", json={"project": "legacy-orders"})).status_code == 409, "one at a time"
        loaded = await http.post("/api/projects", json={"path": str(SAMPLE.parent / "net48-invoices")})
        assert loaded.status_code == 201, "another project can be loaded meanwhile"


async def test_the_page_cannot_reach_other_folders(tmp_path):
    async with client(tmp_path, None) as http:
        for path in (str(SAMPLE), str(tmp_path / ".."), "relative", str(tmp_path / "missing"), str(tmp_path)):
            answer = await http.post("/api/projects", json={"path": path})
            assert answer.status_code == 422 and answer.json()["detail"], path
        assert (await http.get("/api/folders", params={"path": "/"})).status_code == 422
        assert (await http.delete("/api/projects/unknown")).status_code == 404
        assert (await http.delete("/api/projects/legacy-orders")).status_code == 200, "named on the command line"
        assert (await http.get("/api/overview")).json()["projects"] == []


async def test_the_app_starts_without_projects(tmp_path):
    app = create_app(RunStore(tmp_path / "home"), Catalog([], tmp_path, tmp_path / "list.json"), tmp_path, OPTIONS)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://localhost") as http:
        overview = (await http.get("/api/overview")).json()
        assert overview["projects"] == [] and overview["runs"] == []


async def test_other_web_sites_are_refused(tmp_path):
    async with client(tmp_path, None) as http:
        for site, status in (("cross-site", 403), ("same-site", 403), ("same-origin", 200), ("none", 200)):
            answer = await http.get("/api/folders", headers={"Sec-Fetch-Site": site})
            assert answer.status_code == status, site


async def test_a_broken_project_does_not_hide_the_others(tmp_path, fake):  # noqa: F811
    broken = tmp_path / "broken"
    broken.mkdir()
    config = broken / "modernizer.json"
    config.write_text('{"name": "broken", "root_namespace": "Broken"}')
    async with client(tmp_path, fake) as http:
        await http.post("/api/projects", json={"path": str(broken)})
        run_id = (await http.post("/api/runs", json={"project": "broken"})).json()["id"]
        await asyncio.sleep(0.3)
        config.write_text("{")
        overview = await http.get("/api/overview")
        assert overview.status_code == 200
        assert run_id not in [run["id"] for run in overview.json()["runs"]]


async def test_new_runs_use_the_model_chosen_in_the_page(tmp_path, monkeypatch):
    monkeypatch.setattr("modernizer.model_choice.installed_models", lambda: ["ollama:qwen3:8b"])

    class Unavailable:
        async def __aenter__(self):
            raise ToolError("not needed here")

        async def __aexit__(self, *error):
            return None

    projects = {"legacy-orders": "migration", "net6-warehouse": "upgrade"}
    async with client(tmp_path, None, toolbox=lambda *arguments: Unavailable(), root=SAMPLE.parent) as http:
        await http.post("/api/projects", json={"path": str(SAMPLE.parent / "net6-warehouse")})

        async def model_of_new_run(project):
            run_id = (await http.post("/api/runs", json={"project": project})).json()["id"]
            await until(http, run_id, "failed")
            return RunStore(tmp_path / "home").load(run_id).model

        assert (await http.get("/api/model")).json() == {
            "current": "replay",
            "default": "replay",
            "installed": ["ollama:qwen3:8b"],
            "problem": "",
        }
        assert [await model_of_new_run(project) for project in projects] == ["replay", "replay"]
        refused = await http.put("/api/model", json={"name": "anthropic:claude-sonnet-5-6"})
        assert refused.status_code == 422 and "not a local model" in refused.json()["detail"]
        assert (await http.put("/api/model", json={"name": "ollama:qwen3:8b"})).status_code == 200
        assert (await http.get("/api/overview")).json()["model"] == "ollama:qwen3:8b"
        assert [await model_of_new_run(project) for project in projects] == ["ollama:qwen3:8b"] * 2

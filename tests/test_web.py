import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest

pytest.importorskip("fastapi")

from modernizer.runs import RunStore
from modernizer.tools import Toolbox, ToolError
from modernizer.web import create_app

from .test_pipeline import fake  # noqa: F401

SAMPLE = Path(__file__).parents[1] / "samples/legacy-orders"
OPTIONS = {"model": "replay", "sandbox": "docker", "max_attempts": 3}


@asynccontextmanager
async def client(tmp_path, tools, host="localhost", project=SAMPLE, toolbox=None):
    toolbox = toolbox or (lambda sandbox, workspaces: tools)
    app = create_app(RunStore(tmp_path / "home"), [project], tmp_path / "out", OPTIONS, toolbox)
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
        assert overview["projects"] == [{"name": "net6-warehouse", "kind": "upgrade"}]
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


async def test_unknown_projects_runs_and_hosts_are_refused(tmp_path, fake):  # noqa: F811
    async with client(tmp_path, fake) as http:
        assert (await http.post("/api/runs", json={"project": "../../etc"})).status_code == 404
        assert (await http.get("/api/runs/..%2f..%2fsecret")).status_code == 404
        assert (await http.get("/api/runs/abcdef12")).status_code == 404
    async with client(tmp_path, fake, host="evil.example") as http:
        assert (await http.get("/api/overview")).status_code == 400

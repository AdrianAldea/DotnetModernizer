"""End-to-end tests with real MCP servers, a real compiler and, when configured, real PostgreSQL."""

import os
import shutil
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from modernizer.graph import build_graph
from modernizer.knowledge import KnowledgeBase
from modernizer.models import ReplayGenerator
from modernizer.project import Project
from modernizer.report import metrics
from modernizer.tools import Toolbox, ToolError

ROOT = Path(__file__).parents[1]
pytestmark = pytest.mark.skipif(not shutil.which("dotnet"), reason="needs the .NET 10 SDK")
needs_database = pytest.mark.skipif(not os.environ.get("SANDBOX_DATABASE_URL"), reason="needs SANDBOX_DATABASE_URL")


async def run(tmp_path, *, approve=True, max_attempts=3):
    project = Project.load(ROOT / "samples/legacy-orders")
    knowledge = KnowledgeBase(ROOT / "knowledge", tmp_path / "lessons.jsonl")
    config = {"configurable": {"thread_id": "test"}, "recursion_limit": 200}
    async with Toolbox() as tools:
        graph = build_graph(
            project,
            tools,
            ReplayGenerator(project.root / "replay"),
            knowledge,
            max_attempts=max_attempts,
            checkpointer=InMemorySaver(),
        )
        paused = await graph.ainvoke({}, config)
        assert not paused.get("results"), "nothing may be migrated before approval"
        return await graph.ainvoke(Command(resume=approve), config)


async def test_rejected_plan_migrates_nothing(tmp_path):
    state = await run(tmp_path, approve=False)
    assert state["approved"] is False
    assert not state.get("results")


@needs_database
async def test_reflection_repairs_the_failing_units(tmp_path):
    state = await run(tmp_path)
    assert metrics(state["results"]) == {
        "units": 6,
        "passed": 6,
        "passed_first_attempt": 4,
        "passed_after_reflection": 2,
        "needs_review": 0,
        "escalated": 0,
        "blocked": 0,
    }
    assert "60.12 | migrated" in state["results"]["PricingCalculator.cs"]["history"][0]["failure"]
    assert len((tmp_path / "lessons.jsonl").read_text().splitlines()) == 3


@needs_database
async def test_without_retries_failures_escalate_and_block_dependents(tmp_path):
    results = (await run(tmp_path, max_attempts=1))["results"]
    assert results["PricingCalculator.cs"]["status"] == "escalated"
    assert results["usp_GetTopOrders.sql"]["status"] == "escalated"
    assert results["OrderService.cs"]["status"] == "blocked"
    assert not (tmp_path / "lessons.jsonl").exists(), "unproven lessons must not be stored"


async def test_unexecuted_sql_is_never_reported_as_passed(tmp_path, monkeypatch):
    monkeypatch.delenv("SANDBOX_DATABASE_URL", raising=False)
    results = (await run(tmp_path))["results"]
    assert results["schema.sql"]["status"] == "needs_review"
    assert results["PricingCalculator.cs"]["status"] == "passed"


async def test_sandbox_does_not_receive_secrets(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    monkeypatch.setenv("SANDBOX_DATABASE_URL", "postgresql://secret")
    harness = """
    using System;
    public static class Harness
    {
        public static void Main() => Console.WriteLine(
            (Environment.GetEnvironmentVariable("ANTHROPIC_API_KEY") ?? "none") + " "
            + (Environment.GetEnvironmentVariable("SANDBOX_DATABASE_URL") ?? "none")
    #if LEGACY
            + " legacy"
    #endif
        );
    }
    """
    async with Toolbox() as tools:
        result = await tools.call(
            "sandbox", "compare_behavior", legacy_files={}, migrated_files={}, harness=harness, cases="[]"
        )
    assert result["details"] == ["legacy: none none legacy | migrated: none none"]


async def test_sandbox_rejects_paths_in_file_names():
    async with Toolbox() as tools:
        with pytest.raises(ToolError):
            await tools.call("sandbox", "build_csharp", files={"../escape.cs": "class A {}"})

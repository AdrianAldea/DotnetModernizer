"""Starts, continues and describes runs. The command line and the web app both use this module.

There are two kinds of run: a migration rewrites files one by one, and an upgrade moves a whole solution
to a newer .NET version.
"""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import START
from langgraph.types import Command
from pydantic import BaseModel

from . import graph as migration
from . import report as migration_report
from .knowledge import KnowledgeBase
from .models import create_generator, create_model
from .policy import redact
from .project import Project
from .tools import Toolbox, ToolError
from .upgrade import conversation
from .upgrade import graph as upgrade
from .upgrade import report as upgrade_report
from .upgrade.assessment import Check
from .upgrade.fixer import LazyFixer, create_fixer
from .upgrade.workspace import Workspace

REPOSITORY = Path(__file__).resolve().parents[2]
KNOWLEDGE = REPOSITORY / "knowledge"


# An upgrade has more steps: first it must build, then behave the same, and obsolete APIs come last.
DEFAULT_ATTEMPTS = {"migration": 3, "upgrade": 5}


class Settings(BaseModel):
    kind: Literal["migration", "upgrade"] = "migration"
    project: Path
    model: str = "replay"
    max_attempts: int = 3
    sandbox: str = "docker"
    out: Path
    target: int = 0  # upgrades only
    checks: list[Check] = []  # upgrades only


class RunStore:
    """Run settings, checkpoints, copies of solutions and learned lessons, all below one folder."""

    def __init__(self, home: Path) -> None:
        self.home = home.resolve()
        self.checkpoints = self.home / "runs.sqlite"
        self.workspaces = self.home / "upgrades"

    def create(self, project: Path, out: Path, **options) -> tuple[str, Settings]:
        """`max_attempts` may be None or missing. Then the default for the kind of run is used."""
        run_id = uuid.uuid4().hex[:8]
        if options.get("max_attempts") is None:
            options["max_attempts"] = DEFAULT_ATTEMPTS[options.get("kind", "migration")]
        settings = Settings(project=project.resolve(), out=(out / run_id).resolve(), **options)
        self.home.mkdir(parents=True, exist_ok=True)
        (self.home / f"{run_id}.json").write_text(settings.model_dump_json(), "utf-8")
        return run_id, settings

    def load(self, run_id: str) -> Settings:
        path = self.home / f"{run_id}.json"
        if not run_id.isalnum() or not path.exists():
            raise KeyError(run_id)
        return Settings.model_validate_json(path.read_text("utf-8"))

    def list(self) -> list[str]:
        """Newest first."""
        paths = sorted(self.home.glob("*.json"), key=lambda path: path.stat().st_mtime, reverse=True)
        return [path.stem for path in paths]

    def started(self, run_id: str) -> datetime:
        """The settings are written once, when the run is created."""
        return datetime.fromtimestamp((self.home / f"{run_id}.json").stat().st_mtime, UTC)

    def lessons(self, settings: Settings) -> Path:
        """Recorded answers solve the samples, so their lessons would flatter a live model. They get their own file."""
        prefix = "" if settings.kind == "migration" else "upgrade-"
        suffix = "-replay" if settings.model == "replay" else ""
        return self.home / f"{prefix}lessons{suffix}.jsonl"

    def workspace(self, run_id: str, settings: Settings) -> Workspace:
        """The run's private copy of the solution, taken once at the start."""
        folder = self.workspaces / run_id
        if not (folder / "source").exists():
            unfinished = self.workspaces / f"{run_id}-{uuid.uuid4().hex[:6]}"
            Workspace.create(settings.project, unfinished)
            unfinished.rename(folder)  # a crash while copying must not leave half a solution
        return Workspace(folder)


def _config(run_id: str) -> dict:
    return {"configurable": {"thread_id": run_id}, "recursion_limit": 1000, "max_concurrency": 4}


def _migration_graph(settings: Settings, store: RunStore, tools, saver):
    project = Project.load(settings.project)
    generator = create_generator(settings.model, project.root, project.root_namespace) if tools else None
    knowledge = KnowledgeBase(KNOWLEDGE, store.lessons(settings))
    return migration.build_graph(
        project, tools, generator, knowledge, max_attempts=settings.max_attempts, checkpointer=saver
    )


def _upgrade_graph(settings: Settings, store: RunStore, run_id: str, tools, saver):
    def is_relevant(note: str) -> bool:
        return note.startswith("since: ") and float(note.split()[1]) <= settings.target

    fixer = None
    if tools and settings.model != "none":
        # Created here and not when it is first needed, so a wrong name fails before the plan is approved.
        model = None if settings.model == "replay" else create_model(settings.model)
        fixer = LazyFixer(lambda source: create_fixer(model, settings.project, source, settings.target))
    knowledge = KnowledgeBase(KNOWLEDGE / "upgrade", store.lessons(settings), is_relevant)
    return upgrade.build_graph(
        lambda: store.workspace(run_id, settings),
        tools,
        fixer,
        knowledge,
        target=settings.target,
        extra_checks=settings.checks,
        max_attempts=settings.max_attempts,
        checkpointer=saver,
    )


def _build(settings: Settings, store: RunStore, run_id: str, tools, saver):
    if settings.kind == "upgrade":
        return _upgrade_graph(settings, store, run_id, tools, saver)
    return _migration_graph(settings, store, tools, saver)


def _status(snapshot) -> str:
    if snapshot.interrupts:
        return "waiting"
    if snapshot.next or not snapshot.values:
        return "paused"
    return "finished" if snapshot.values.get("approved") else "rejected"


def _describe(settings: Settings, snapshot) -> dict:
    values = snapshot.values
    run = {"status": _status(snapshot), "kind": settings.kind, "out": str(settings.out)}
    if settings.kind == "upgrade":
        out = str(upgrade_report.folder(settings.out, values))
        return run | upgrade_report.describe(values) | {"out": out}
    return run | {
        "plan": values.get("plan", []),
        "results": values.get("results", {}),
        "integration": values.get("integration"),
        "metrics": migration_report.metrics(values.get("results", {})),
    }


async def check_environment(tools: Toolbox, kind: str) -> str:
    """Raise if .NET code cannot run. Return a warning if SQL cannot."""
    environment = await tools.call("sandbox", "check_environment")
    if not environment["dotnet"]["ok"]:
        raise ToolError(f"The {environment['mode']} sandbox is not ready. {environment['dotnet']['details'][0]}")
    if kind == "migration" and not environment["database"]["ok"]:
        return f"SQL will be generated but NOT executed. {environment['database']['details'][0]}"
    return ""


async def read(store: RunStore, run_id: str) -> dict:
    """Describe a run without starting any tools."""
    settings = store.load(run_id)
    async with AsyncSqliteSaver.from_conn_string(str(store.checkpoints)) as saver:
        graph = _build(settings, store, run_id, None, saver)
        return _describe(settings, await graph.aget_state(_config(run_id)))


async def add_message(store: RunStore, run_id: str, message: str, *, only_answer: bool = False) -> None:
    """Write to the model of a finished upgrade. `advance` then lets it answer and try again.

    The message is stored first, so it is not lost when Docker is off or the app is closed.
    """
    settings, config = store.load(run_id), _config(run_id)
    if settings.kind != "upgrade":
        raise ValueError("You can only write to the AI about an upgrade.")
    if settings.model in ("none", "replay"):
        raise ValueError("This run did not use an AI model. Choose one on the start page, then start a new run.")
    async with AsyncSqliteSaver.from_conn_string(str(store.checkpoints)) as saver:
        graph = _build(settings, store, run_id, None, saver)
        snapshot = await graph.aget_state(config)
        if _status(snapshot) != "finished" or snapshot.values["outcome"] == "baseline_failed":
            raise ValueError("You can write to the AI when the upgrade has ended with a result.")
        update = conversation.asked(snapshot.values["attempt"], redact(message), only_answer)
        await graph.aupdate_state(config, update, as_node=START)  # as if the graph was called again


async def advance(
    store: RunStore,
    run_id: str,
    *,
    approve: bool | None = None,
    on_event: Callable[[dict], None] = lambda event: None,
    toolbox: Callable[[str, str], Toolbox] = Toolbox,
) -> dict:
    """Run until the plan needs approval or the run ends. Call it again to continue.

    Migration events are {"unit", "step", "attempt"} while a file is in progress and {"unit", "result"}
    when it is done. Upgrade events are {"step", "attempt"}. Both can send {"warning"}.
    """
    settings, config = store.load(run_id), _config(run_id)
    async with (
        AsyncSqliteSaver.from_conn_string(str(store.checkpoints)) as saver,
        toolbox(settings.sandbox, str(store.workspaces)) as tools,
    ):
        graph = _build(settings, store, run_id, tools, saver)
        snapshot = await graph.aget_state(config)
        status = _status(snapshot)
        if status in ("finished", "rejected") or (status == "waiting" and approve is None):
            return _finish(store, run_id, settings, snapshot)
        if warning := await check_environment(tools, settings.kind):
            on_event({"warning": warning})
        if status == "waiting":
            work = Command(resume=approve)
        else:
            work = None if snapshot.values or snapshot.next else {}
        async for path, mode, data in graph.astream(work, config, stream_mode=["updates", "custom"], subgraphs=True):
            if mode == "custom":
                on_event(data)
            elif not path:
                for change in data.values():
                    if isinstance(change, dict):
                        for unit, result in (change.get("results") or {}).items():
                            on_event({"unit": unit, "result": result})
        return _finish(store, run_id, settings, await graph.aget_state(config))


def _finish(store: RunStore, run_id: str, settings: Settings, snapshot) -> dict:
    description = _describe(settings, snapshot)
    # report.json is written last. If it exists, the user may already have edited the files.
    out = Path(description["out"])
    if description["status"] == "finished" and not (out / "report.json").exists():
        if settings.kind == "upgrade":
            workspace = store.workspace(run_id, settings)
            upgrade_report.write_report(workspace, settings.model, snapshot.values, out)
        else:
            project = Project.load(settings.project)
            migration_report.write_report(project, settings.model_dump(), snapshot.values, out)
    return description


def succeeded(run: dict) -> bool:
    if run["kind"] == "upgrade":
        return run["outcome"] == "upgraded"
    return run["metrics"]["passed"] == run["metrics"]["units"] and run["integration"]["ok"]

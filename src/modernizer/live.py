"""The runs that the web app has started, and how it shows a run.

The checkpoints hold everything that must survive a restart. This module adds what happens right now.
"""

import asyncio
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field

from .policy import redact
from .project import Project
from .report import evidence
from .runs import RunStore, Settings, advance, read
from .upgrade.workspace import Workspace


class Busy(Exception):
    """Only one run can be active, because runs share the sandbox and take minutes."""


@dataclass
class Activity:
    """What a run is doing right now."""

    task: asyncio.Task | None = None
    steps: dict[str, dict] = field(default_factory=dict)  # by unit; "" is the whole run
    results: dict[str, dict] = field(default_factory=dict)
    warning: str = ""
    error: str = ""

    @property
    def is_running(self) -> bool:
        return self.task is not None and not self.task.done()

    def follow(self, event: dict) -> None:
        """Take over an event of `runs.advance`."""
        if "warning" in event:
            self.warning = event["warning"]
        elif "result" in event:
            self.steps.pop(event["unit"], None)
            self.results[event["unit"]] = event["result"]
        else:
            self.steps[event.get("unit", "")] = {"step": event["step"], "attempt": event["attempt"]}


class LiveRuns:
    def __init__(self, store: RunStore, toolbox) -> None:
        self._store, self._toolbox = store, toolbox
        self._activities: dict[str, Activity] = {}

    @property
    def active(self) -> str | None:
        """The id of the run that is working now."""
        activities = list(self._activities.items())  # a copy, because the web app also asks from other threads
        return next((run_id for run_id, activity in activities if activity.is_running), None)

    def require_idle(self) -> None:
        if self.active:
            raise Busy("Another run is active. Wait until it stops.")

    def start(self, run_id: str, approve: bool | None = None) -> None:
        """Continue the run in the background."""
        self.require_idle()
        activity = self._activities[run_id] = Activity()

        async def work() -> None:
            try:
                await advance(self._store, run_id, approve=approve, on_event=activity.follow, toolbox=self._toolbox)
            except Exception as error:
                activity.error = _message(error)

        activity.task = asyncio.create_task(work())

    async def stop(self) -> None:
        """Checkpoints make the stopped run resumable."""
        for activity in self._activities.values():
            if activity.is_running:
                activity.task.cancel()
                with suppress(asyncio.CancelledError, Exception):
                    await activity.task

    async def describe(self, run_id: str, settings: Settings) -> dict:
        run, activity = await read(self._store, run_id), self._activities.get(run_id, Activity())
        common = {
            "id": run_id,
            "kind": settings.kind,
            "model": settings.model,
            "sandbox": settings.sandbox,
            "out": str(settings.out),
            "status": "running" if activity.is_running else "failed" if activity.error else run["status"],
            "error": activity.error,
            "warning": activity.warning,
        }
        if settings.kind == "upgrade":
            return common | _upgrade(settings, run, activity, lambda: self._store.workspace(run_id, settings))
        return common | _migration(settings, run, activity)


def _message(error: BaseException) -> str:
    while isinstance(error, BaseExceptionGroup):  # MCP task groups wrap every error
        error = error.exceptions[0]
    return str(error) or type(error).__name__


def _migration(settings: Settings, run: dict, activity: Activity) -> dict:
    project = Project.load(settings.project)
    results, units = run["results"] | activity.results, []
    for unit in run["plan"]:
        result, step = results.get(unit["id"]), activity.steps.get(unit["id"])
        units.append(
            {
                **unit,
                "status": result["status"] if result else "running" if step else "pending",
                "step": step,
                "evidence": evidence(result) if result else "",
                "level": result["level"] if result else "",
                "legacy": redact(project.source_of(unit)),
                "code": result["code"] if result else "",
                "attempts": result["attempts"] if result else 0,
                "history": result["history"] if result else [],
            }
        )
    metrics = run["metrics"]
    summary = f"{metrics['passed']} of {metrics['units']} files passed" if run["status"] == "finished" else ""
    return {"units": units, "metrics": metrics, "integration": run["integration"], "summary": summary}


_UPGRADE_KEYS = (
    "assessment",
    "outcome",
    "evidence",
    "problems",
    "history",
    "review",
    "remaining",
    "unstable",
    "failing_before",
    "baseline_note",
    "usage",
)


def _upgrade(settings: Settings, run: dict, activity: Activity, workspace_of: Callable[[], Workspace]) -> dict:
    files = []
    if run["assessment"]:
        planned = run["assessment"]["files"]
        changed = run["files"] or planned
        workspace = workspace_of()
        original = set(workspace.paths()) if changed else set()
        edited = {path for entry in run["history"] for path in entry.get("edited", [])}
        for path, text in sorted(changed.items()):
            before = redact(workspace.read(path)) if path in original else ""
            by_ai = path not in planned and path in edited
            files.append({"path": path, "before": before, "after": redact(text or ""), "by_ai": by_ai})
    details = {key: run[key] for key in _UPGRADE_KEYS}
    return details | {
        "target": settings.target,
        "step": activity.steps.get(""),
        "files": files,
        "summary": run["evidence"],
    }

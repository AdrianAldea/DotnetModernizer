"""The web app: a small API over `runs.py`, plus the built React frontend.

It is a local tool. It listens on localhost only, and the page can only load folders below the root from
the command line. The model and the sandbox come from there too, so the page cannot choose them.
"""

import asyncio
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .catalog import Catalog, Offer
from .policy import redact
from .project import Project
from .report import evidence
from .runs import REPOSITORY, RunStore, Settings, advance, read
from .tools import Toolbox
from .upgrade.fixer import default_model
from .upgrade.frameworks import OLDEST_TARGET, RECOMMENDED, SUPPORT_ENDS, parse_target

FRONTEND = REPOSITORY / "web" / "dist"


class NewRun(BaseModel):
    project: str
    target: int = RECOMMENDED  # only for upgrades


class NewProject(BaseModel):
    path: str


class Decision(BaseModel):
    approved: bool


@dataclass
class Activity:
    """What a run is doing right now. The checkpoints hold everything that must survive a restart."""

    task: asyncio.Task | None = None
    steps: dict[str, dict] = field(default_factory=dict)  # by unit; "" is the whole run
    results: dict[str, dict] = field(default_factory=dict)
    warning: str = ""
    error: str = ""

    @property
    def is_running(self) -> bool:
        return self.task is not None and not self.task.done()


def _message(error: BaseException) -> str:
    while isinstance(error, BaseExceptionGroup):  # MCP task groups wrap every error
        error = error.exceptions[0]
    return str(error) or type(error).__name__


def _migration(store: RunStore, run_id: str, settings: Settings, run: dict, activity: Activity) -> dict:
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
    "baseline_note",
    "usage",
)


def _upgrade(store: RunStore, run_id: str, settings: Settings, run: dict, activity: Activity) -> dict:
    files = []
    if run["assessment"]:
        planned = run["assessment"]["files"]
        changed = run["files"] or planned
        workspace = store.workspace(run_id, settings)
        original = set(workspace.paths()) if changed else set()
        for path, text in sorted(changed.items()):
            before = redact(workspace.read(path)) if path in original else ""
            files.append({"path": path, "before": before, "after": redact(text or ""), "by_ai": path not in planned})
    details = {key: run[key] for key in _UPGRADE_KEYS}
    return details | {
        "target": settings.target,
        "step": activity.steps.get(""),
        "files": files,
        "summary": run["evidence"],
    }


def create_app(store: RunStore, catalog: Catalog, out: Path, options: dict, toolbox=Toolbox) -> FastAPI:
    activities: dict[str, Activity] = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        for activity in activities.values():  # checkpoints make these runs resumable
            if activity.is_running:
                activity.task.cancel()
                with suppress(asyncio.CancelledError, Exception):
                    await activity.task

    app = FastAPI(title="dotnet-modernizer", lifespan=lifespan)
    # Without this check, a hostile web page could reach the API through DNS rebinding.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    @app.middleware("http")
    async def refuse_other_sites(request: Request, call_next):
        """Any web page can send requests to localhost, even if it cannot read the answers."""
        if request.headers.get("sec-fetch-site", "none") not in ("same-origin", "none"):
            return JSONResponse({"detail": "Requests from other sites are refused."}, 403)
        return await call_next(request)

    def start(run_id: str, approve: bool | None = None) -> None:
        if any(activity.is_running for activity in activities.values()):
            raise HTTPException(409, "Another run is active. Wait until it stops.")
        activity = activities[run_id] = Activity()

        def on_event(event: dict) -> None:
            if "warning" in event:
                activity.warning = event["warning"]
            elif "result" in event:
                activity.steps.pop(event["unit"], None)
                activity.results[event["unit"]] = event["result"]
            else:
                activity.steps[event.get("unit", "")] = {"step": event["step"], "attempt": event["attempt"]}

        async def work() -> None:
            try:
                await advance(store, run_id, approve=approve, on_event=on_event, toolbox=toolbox)
            except Exception as error:
                activity.error = _message(error)

        activity.task = asyncio.create_task(work())

    def find(run_id: str) -> tuple[Offer, Settings]:
        """Runs of projects that this server does not offer stay hidden."""
        with suppress(KeyError):
            settings = store.load(run_id)
            if offer := catalog.at(settings.project):
                return offer, settings
        raise HTTPException(404, "Unknown run")

    async def describe(run_id: str) -> dict:
        offer, settings = find(run_id)
        run, activity = await read(store, run_id), activities.get(run_id, Activity())
        common = {
            "id": run_id,
            "kind": settings.kind,
            "project": offer.name,
            "model": settings.model,
            "sandbox": settings.sandbox,
            "out": str(settings.out),
            "status": "running" if activity.is_running else "failed" if activity.error else run["status"],
            "error": activity.error,
            "warning": activity.warning,
        }
        details = _upgrade if settings.kind == "upgrade" else _migration
        return common | details(store, run_id, settings, run, activity)

    @app.get("/api/overview")
    async def overview() -> dict:
        runs = []
        for run_id in store.list():
            with suppress(HTTPException, ValueError, OSError):  # one broken project must not hide the others
                run = await describe(run_id)
                keys = ("id", "kind", "project", "model", "status", "summary")
                runs.append({key: run[key] for key in keys})
            if len(runs) == 20:
                break
        return {
            "projects": [
                {"name": offer.name, "kind": offer.kind, "path": str(offer.root), "removable": offer.is_loaded}
                for offer in catalog.offers
            ],
            "targets": sorted((version for version in SUPPORT_ENDS if version >= OLDEST_TARGET), reverse=True),
            "recommended": RECOMMENDED,
            "model": options["model"],
            "sandbox": options["sandbox"],
            "runs": runs,
        }

    # These three are not async, so FastAPI runs them in a thread and a slow disk does not block the server.
    @app.get("/api/folders")
    def folders(path: str = "") -> dict:
        try:
            return catalog.browse(path)
        except (ValueError, OSError) as error:
            raise HTTPException(422, str(error)) from None

    @app.post("/api/projects", status_code=201)
    def load(new: NewProject) -> dict:
        try:
            return {"name": catalog.load(new.path).name}
        except (ValueError, OSError) as error:
            raise HTTPException(422, str(error)) from None

    @app.delete("/api/projects/{name:path}")
    def remove(name: str) -> dict:
        offer = catalog.get(name)
        if offer is None or not offer.is_loaded:
            raise HTTPException(404, "Unknown project")
        for run_id, activity in activities.items():
            if activity.is_running and store.load(run_id).project == offer.root:
                raise HTTPException(409, "A run of this project is active. Wait until it stops.")
        catalog.remove(name)
        return {"name": name}

    @app.post("/api/runs", status_code=201)
    async def create(new: NewRun) -> dict:
        offer = catalog.get(new.project)
        if offer is None:
            raise HTTPException(404, "Unknown project")
        if any(activity.is_running for activity in activities.values()):
            raise HTTPException(409, "Another run is active. Wait until it stops.")
        chosen = dict(options)
        if offer.kind == "upgrade":
            try:
                chosen |= {"kind": "upgrade", "target": parse_target(str(new.target))}
            except ValueError as error:
                raise HTTPException(422, str(error)) from None
            chosen["model"] = default_model(offer.root, chosen["target"], options["model"])
        run_id, _ = store.create(offer.root, out, **chosen)
        start(run_id)
        return {"id": run_id}

    @app.get("/api/runs/{run_id}")
    async def get(run_id: str) -> dict:
        return await describe(run_id)

    @app.post("/api/runs/{run_id}/decision", status_code=202)
    async def decide(run_id: str, decision: Decision) -> dict:
        if (await describe(run_id))["status"] != "waiting":
            raise HTTPException(409, "This run is not waiting for approval.")
        start(run_id, decision.approved)
        return {"id": run_id}

    @app.post("/api/runs/{run_id}/continue", status_code=202)
    async def resume(run_id: str) -> dict:
        if (await describe(run_id))["status"] not in ("paused", "failed"):
            raise HTTPException(409, "This run cannot be continued.")
        start(run_id)
        return {"id": run_id}

    if FRONTEND.exists():
        app.mount("/", StaticFiles(directory=FRONTEND, html=True))
    else:

        @app.get("/")
        async def not_built() -> HTMLResponse:
            return HTMLResponse("<h1>Build the web app first</h1><pre>cd web\nnpm ci\nnpm run build</pre>", 503)

    return app


def serve(store: RunStore, projects: list[Path], root: Path, out: Path, options: dict, port: int) -> None:
    catalog = Catalog(projects, root, store.home / "web" / "projects.json")
    for reason in catalog.skipped:
        print(f"Skipped a project that was loaded earlier. {reason}")
    app = create_app(store, catalog, out, options)
    print(f"Open http://localhost:{port}")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")

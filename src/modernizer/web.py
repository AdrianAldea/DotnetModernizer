"""The web app: a small API over `runs.py`, plus the built React frontend.

It is a local tool. It listens on localhost only, and the page can only load folders below the root from
the command line. It can choose a model that is installed in Ollama. Other models and the sandbox come from
the command line, so the page cannot choose them.
"""

from contextlib import asynccontextmanager, suppress
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .catalog import Catalog, Offer
from .live import Busy, LiveRuns
from .model_choice import ModelChoice
from .runs import REPOSITORY, RunStore, Settings, add_message
from .tools import Toolbox
from .upgrade.fixer import default_model
from .upgrade.frameworks import OLDEST_TARGET, RECOMMENDED, SUPPORT_ENDS, parse_target

FRONTEND = REPOSITORY / "web" / "dist"


class NewRun(BaseModel):
    project: str
    target: int = RECOMMENDED  # only for upgrades


class NewProject(BaseModel):
    path: str


class NewModel(BaseModel):
    name: str


class Decision(BaseModel):
    approved: bool


class Message(BaseModel):
    text: str = Field(max_length=4000, pattern=r"\S")
    only_answer: bool = False  # a question, so nothing may be changed


def create_app(store: RunStore, catalog: Catalog, out: Path, options: dict, toolbox=Toolbox) -> FastAPI:
    live = LiveRuns(store, toolbox)
    model = ModelChoice(options["model"], options["sandbox"], store.home / "web" / "model.json")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        await live.stop()

    app = FastAPI(title="dotnet-modernizer", lifespan=lifespan)
    # Without this check, a hostile web page could reach the API through DNS rebinding.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    @app.middleware("http")
    async def refuse_other_sites(request: Request, call_next):
        """Any web page can send requests to localhost, even if it cannot read the answers."""
        if request.headers.get("sec-fetch-site", "none") not in ("same-origin", "none"):
            return JSONResponse({"detail": "Requests from other sites are refused."}, 403)
        return await call_next(request)

    @app.exception_handler(Busy)
    async def refuse_second_run(request: Request, error: Busy) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, 409)

    def find(run_id: str) -> tuple[Offer, Settings]:
        """Runs of projects that this server does not offer stay hidden."""
        with suppress(KeyError):
            settings = store.load(run_id)
            if offer := catalog.at(settings.project):
                return offer, settings
        raise HTTPException(404, "Unknown run")

    async def describe(run_id: str) -> dict:
        offer, settings = find(run_id)
        return {"project": offer.name} | await live.describe(run_id, settings)

    @app.get("/api/overview")
    async def overview() -> dict:
        runs = []
        for run_id in store.list():
            with suppress(HTTPException, ValueError, OSError):  # one broken project must not hide the others
                run = await describe(run_id)
                keys = ("id", "kind", "project", "model", "status", "summary")
                more = {"target": run.get("target"), "started": store.started(run_id).isoformat()}
                runs.append({key: run[key] for key in keys} | more)
            if len(runs) == 20:
                break
        return {
            "projects": [{"name": offer.name, "kind": offer.kind, "path": str(offer.root)} for offer in catalog.offers],
            "targets": sorted((version for version in SUPPORT_ENDS if version >= OLDEST_TARGET), reverse=True),
            "recommended": RECOMMENDED,
            "model": model.current,
            "sandbox": options["sandbox"],
            "runs": runs,
        }

    # These are not async, so FastAPI runs them in a thread and a slow disk does not block the server.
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
        if offer is None:
            raise HTTPException(404, "Unknown project")
        if live.active and store.load(live.active).project == offer.root:
            raise HTTPException(409, "A run of this project is active. Wait until it stops.")
        catalog.remove(name)
        return {"name": name}

    @app.get("/api/model")
    def models() -> dict:
        return model.describe()

    @app.put("/api/model")
    def choose_model(new: NewModel) -> dict:
        try:
            model.choose(new.name)
        except (ValueError, OSError) as error:
            raise HTTPException(422, str(error)) from None
        return {"name": new.name}

    @app.post("/api/runs", status_code=201)
    async def create(new: NewRun) -> dict:
        offer = catalog.get(new.project)
        if offer is None:
            raise HTTPException(404, "Unknown project")
        live.require_idle()
        chosen = options | {"model": model.current}
        if offer.kind == "upgrade":
            try:
                chosen |= {"kind": "upgrade", "target": parse_target(str(new.target))}
            except ValueError as error:
                raise HTTPException(422, str(error)) from None
            chosen["model"] = default_model(offer.root, chosen["target"], model.current)
        run_id, _ = store.create(offer.root, out, **chosen)
        live.start(run_id)
        return {"id": run_id}

    @app.get("/api/runs/{run_id}")
    async def get(run_id: str) -> dict:
        return await describe(run_id)

    @app.post("/api/runs/{run_id}/decision", status_code=202)
    async def decide(run_id: str, decision: Decision) -> dict:
        if (await describe(run_id))["status"] != "waiting":
            raise HTTPException(409, "This run is not waiting for approval.")
        live.start(run_id, decision.approved)
        return {"id": run_id}

    @app.post("/api/runs/{run_id}/continue", status_code=202)
    async def resume(run_id: str) -> dict:
        if (await describe(run_id))["status"] not in ("paused", "failed"):
            raise HTTPException(409, "This run cannot be continued.")
        live.start(run_id)
        return {"id": run_id}

    @app.post("/api/runs/{run_id}/messages", status_code=202)
    async def write(run_id: str, message: Message) -> dict:
        find(run_id)
        live.require_idle()
        try:
            await add_message(store, run_id, message.text.strip(), only_answer=message.only_answer)
        except ValueError as error:
            raise HTTPException(409, str(error)) from None
        live.start(run_id)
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

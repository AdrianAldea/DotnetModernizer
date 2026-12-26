"""The LangGraph workflow.

    analyze (parallel) -> plan -> approve (human) -> dispatch <-> migrate (parallel) -> integrate

`migrate` is a subgraph: retrieve -> generate -> verify -> accept, or reflect and try again.
"""

import operator
from typing import Annotated, Literal, TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, RetryPolicy, Send, interrupt

from .knowledge import KnowledgeBase
from .models import AnswerError, Candidate, Generator, Usage, add_usage
from .planner import build_plan, ready_units, upstream
from .policy import redact, violations
from .project import Project
from .tools import Toolbox

RETRIEVED_NOTES = 3
# Repeats a node after a transient API error such as a rate limit. Wrong answers use `reflect` instead.
_API_RETRY = RetryPolicy(max_attempts=4, initial_interval=2.0)


def _merge(left: dict, right: dict) -> dict:
    return {**left, **right}


def _add_usage(left: dict, right: dict) -> dict:
    return {key: left.get(key, 0) + right.get(key, 0) for key in left | right}


class State(TypedDict, total=False):
    analyses: Annotated[dict[str, dict], _merge]
    plan: list[dict]
    approved: bool
    results: Annotated[dict[str, dict], _merge]
    integration: dict


class UnitState(TypedDict, total=False):
    unit: dict
    dependencies: dict[str, dict]  # accepted upstream files: id -> {"target", "code"}
    attempt: int
    notes: list[dict]
    code: str
    author_notes: str
    unusable: str  # why the model's last answer could not be used, or empty
    failure: str
    level: str
    usage: Annotated[dict[str, float], _add_usage]
    history: Annotated[list[dict], operator.add]
    results: Annotated[dict[str, dict], _merge]


class UnitOutput(TypedDict):
    results: Annotated[dict[str, dict], _merge]


def knowledge_query(unit: dict, source: str, failure: str = "") -> str:
    """Evaluation showed that adding the source finds notes that the detected risks alone miss."""
    return " ".join([unit["kind"], *(risk["description"] for risk in unit["risks"]), source, failure])


async def analyze_projects(projects: dict[str, Project], tools: Toolbox) -> dict[str, dict[str, dict]]:
    """Analyze the C# files of several projects in one call, because starting the analyzer is slow."""
    sources = {
        key: {source["id"]: source for source in project.sources() if source["kind"] == "csharp"}
        for key, project in projects.items()
    }
    texts = {
        key: {name: projects[key].read(source["path"]) for name, source in files.items()}
        for key, files in sources.items()
    }
    found = await tools.call("analysis", "analyze_csharp", projects=texts)
    return {key: {name: found[key][name] | source for name, source in files.items()} for key, files in sources.items()}


async def _check(state: UnitState, project: Project, tools: Toolbox) -> tuple[dict, str]:
    """Return (result, level). `ok` is None when the check could not run."""
    unit, code = state["unit"], state["code"]
    if state["unusable"]:
        return {"ok": False, "details": [state["unusable"]]}, "answer"
    if problems := violations(unit["kind"], code):
        return {"ok": False, "details": problems}, "policy"
    dependencies = list(state["dependencies"].values())
    if unit["kind"] == "sql":
        return await _check_sql(unit, code, dependencies, project, tools)
    return await _check_csharp(unit, code, dependencies, project, tools)


async def _check_sql(
    unit: dict, code: str, dependencies: list[dict], project: Project, tools: Toolbox
) -> tuple[dict, str]:
    sources = unit["sources"]
    setup = [item["code"] for item in dependencies]
    setup += [project.read(project.sql_setup[name]) for name in sources if name in project.sql_setup]
    checks = [project.read(project.sql_checks[name]) for name in sources if name in project.sql_checks]
    result = await tools.call("sandbox", "validate_sql", setup=setup, candidate=code, checks="\n".join(checks))
    if result["ok"] is None or result.get("stage") == "setup":  # broken setup is not the candidate's fault
        return result | {"ok": None}, "not executed"
    return result, "executed" if checks else "applied"


async def _check_csharp(
    unit: dict, code: str, dependencies: list[dict], project: Project, tools: Toolbox
) -> tuple[dict, str]:
    files = {item["target"]: item["code"] for item in dependencies} | {unit["target"]: code}
    checked = [name for name in unit["sources"] if name in project.behavior_checks]
    if not checked:
        return await tools.call("sandbox", "build_csharp", files=files), "compiled"
    expected, details = {}, []
    for name in checked:
        behavior = project.behavior_checks[name]
        result = await tools.call(
            "sandbox",
            "compare_behavior",
            legacy_files={file: project.read(f"{project.csharp_dir}/{file}") for file in behavior.legacy_files},
            migrated_files=files,
            harness=project.harness(behavior),
            cases=project.read(behavior.cases),
        )
        if not result["ok"]:
            return result, "behavior" if result["compiled"] else "compiled"
        expected[name] = result["expected"]
        details += result["details"]
    return {"ok": True, "details": details, "expected": expected}, "behavior"


async def _ask_for_code(generator: Generator, request: dict) -> tuple[Candidate, Usage]:
    """Ask once more if the answer is code that already failed, because checking it again would waste the attempt.

    The second question leaves out the failed code, because models tend to copy what they see.
    """
    candidate, usage = await generator.migrate(request)
    if candidate.code.strip() not in {entry["code"].strip() for entry in request["history"] if entry["code"]}:
        return candidate, usage
    history = [{name: value for name, value in entry.items() if name != "code"} for entry in request["history"]]
    question = request | {"previous_code": None, "history": history, "repeats": request["attempt"]}
    try:
        candidate, again = await generator.migrate(question)
    except AnswerError as error:
        error.usage = add_usage(usage, error.usage)
        raise
    return candidate, add_usage(usage, again)


def build_unit_graph(
    project: Project, tools: Toolbox, generator: Generator, knowledge: KnowledgeBase, max_attempts: int
):
    def announce(state: UnitState, step: str, attempt: int) -> None:
        get_stream_writer()({"unit": state["unit"]["id"], "step": step, "attempt": attempt})

    async def retrieve(state: UnitState) -> dict:
        unit = state["unit"]
        query = knowledge_query(unit, project.source_of(unit), state.get("failure", ""))
        notes = [{"source": note.source, "text": note.text} for note in knowledge.search(query, RETRIEVED_NOTES)]
        return {"notes": notes, "attempt": state.get("attempt", 0) + 1}

    async def generate(state: UnitState) -> dict:
        announce(state, "writing", state["attempt"])
        request = {
            "unit": state["unit"],
            "attempt": state["attempt"],
            "legacy_source": redact(project.source_of(state["unit"])),
            "contract": [project.contracts[name] for name in state["unit"]["sources"] if name in project.contracts],
            "migrated_dependencies": state["dependencies"],
            "knowledge": state["notes"],
            "previous_code": state.get("code"),
            "history": state.get("history", []),
        }
        try:
            candidate, usage = await _ask_for_code(generator, request)
        except AnswerError as error:
            return {"code": "", "author_notes": "", "unusable": str(error), "usage": error.usage.model_dump()}
        return {"code": candidate.code, "author_notes": candidate.notes, "unusable": "", "usage": usage.model_dump()}

    async def verify(state: UnitState) -> Command[Literal["reflect", "__end__"]]:
        announce(state, "verifying", state["attempt"])
        checked, level = await _check(state, project, tools)
        ok, details = checked["ok"], checked["details"]
        unit, attempt, history = state["unit"], state["attempt"], state.get("history", [])
        failure = "\n".join(details)
        if ok is False and attempt < max_attempts:
            return Command(update={"failure": failure, "level": level}, goto="reflect")
        if ok is False:
            history = [*history, {"attempt": attempt, "level": level, "failure": failure}]
            history[-1] |= {"lesson": "", "code": state["code"]}
        elif ok:
            for entry in history:  # the fix is proven now, so later units may reuse the lesson
                if entry["lesson"]:
                    knowledge.remember(unit["id"], entry["lesson"])
        result = {
            "status": {True: "passed", None: "needs_review", False: "escalated"}[ok],
            "level": level,
            "details": details,
            "expected": checked.get("expected", {}),
            "attempts": attempt,
            "history": history,
            "notes": state.get("author_notes", ""),
            "usage": state.get("usage", {}),
            "target": unit["target"],
            "code": state["code"],
        }
        return Command(update={"results": {unit["id"]: result}}, goto=END)

    async def reflect(state: UnitState) -> dict:
        entry = {"attempt": state["attempt"], "level": state["level"], "failure": state["failure"]}
        entry |= {"lesson": "", "code": state["code"]}
        if state["unusable"]:  # there is no code to explain
            return {"history": [entry]}
        announce(state, "reflecting", state["attempt"])
        request = {
            "unit": state["unit"],
            "attempt": state["attempt"],
            "legacy_source": redact(project.source_of(state["unit"])),
            "code": state["code"],
            "failure": state["failure"],
        }
        try:
            reflection, usage = await generator.reflect(request)
            entry["lesson"] = reflection.lesson
        except AnswerError as error:  # the next attempt still sees the failure itself
            usage = error.usage
        return {"history": [entry], "usage": usage.model_dump()}

    graph = StateGraph(UnitState, output_schema=UnitOutput)
    graph.add_node("retrieve", retrieve)
    graph.add_node("generate", generate, retry_policy=_API_RETRY)
    graph.add_node("verify", verify)
    graph.add_node("reflect", reflect, retry_policy=_API_RETRY)
    graph.add_edge(START, "retrieve")
    graph.add_edge("retrieve", "generate")
    graph.add_edge("generate", "verify")
    graph.add_edge("reflect", "retrieve")
    return graph.compile()


def build_graph(
    project: Project,
    tools: Toolbox,
    generator: Generator,
    knowledge: KnowledgeBase,
    *,
    max_attempts: int = 3,
    checkpointer=None,
):
    def fan_out_analysis(state: State) -> list[Send]:
        sources = project.sources()
        if not sources:
            raise ValueError(f"No .cs or .sql files found in {project.root}")
        csharp = [source for source in sources if source["kind"] == "csharp"]
        sends = [Send("analyze_sql", source) for source in sources if source["kind"] == "sql"]
        return sends + ([Send("analyze_csharp", {"sources": csharp})] if csharp else [])

    async def analyze_csharp(state: dict) -> dict:
        return {"analyses": (await analyze_projects({"": project}, tools))[""]}

    async def analyze_sql(source: dict) -> dict:
        analysis = await tools.call("analysis", "analyze_tsql", source=project.read(source["path"]))
        return {"analyses": {source["id"]: analysis | source}}

    async def plan(state: State) -> dict:
        return {"plan": build_plan(state["analyses"], project)}

    async def approve(state: State) -> Command[Literal["dispatch", "__end__"]]:
        approved = interrupt({"question": "Approve this migration plan?", "plan": state["plan"]}) is True
        return Command(update={"approved": approved}, goto="dispatch" if approved else END)

    async def dispatch(state: State) -> Command[Literal["migrate", "dispatch", "integrate"]]:
        results = state.get("results", {})
        ready, blocked = ready_units(state["plan"], results)
        if blocked:
            skipped = {"status": "blocked", "level": "none", "attempts": 0, "code": ""}
            skipped |= {"details": ["A dependency was not migrated"], "history": [], "expected": {}}
            update = {unit["id"]: skipped | {"target": unit["target"]} for unit in blocked}
            return Command(update={"results": update}, goto="dispatch")
        if not ready:
            return Command(goto="integrate")
        sends = []
        for unit in ready:
            accepted = {
                name: {"target": results[name]["target"], "code": results[name]["code"]}
                for name in upstream(state["plan"], unit["id"])
            }
            sends.append(Send("migrate", {"unit": unit, "dependencies": accepted}))
        return Command(goto=sends)

    async def integrate(state: State) -> dict:
        """Check the accepted files together: files that pass alone can still clash with each other."""
        accepted: dict[str, list[tuple[str, str]]] = {"csharp": [], "sql": []}
        for unit in state["plan"]:
            result = state["results"][unit["id"]]
            if result["status"] in ("passed", "needs_review"):
                accepted[unit["kind"]].append((result["target"], result["code"]))
        problems = []
        if accepted["csharp"]:
            built = await tools.call("sandbox", "build_csharp", files=dict(accepted["csharp"]))
            problems += [] if built["ok"] else built["details"]
        if accepted["sql"]:
            scripts = [code for _, code in accepted["sql"]]
            applied = await tools.call("sandbox", "validate_sql", setup=scripts[:-1], candidate=scripts[-1])
            problems += applied["details"] if applied["ok"] is False else []
        return {"integration": {"ok": not problems, "details": problems}}

    graph = StateGraph(State)
    graph.add_node("analyze_csharp", analyze_csharp)
    graph.add_node("analyze_sql", analyze_sql)
    graph.add_node("plan", plan)
    graph.add_node("approve", approve)
    graph.add_node("dispatch", dispatch)
    graph.add_node("migrate", build_unit_graph(project, tools, generator, knowledge, max_attempts))
    graph.add_node("integrate", integrate)
    graph.add_conditional_edges(START, fan_out_analysis, ["analyze_csharp", "analyze_sql"])
    # Two edges and not one with a list: a list waits for both nodes, and a project may have only C# or only SQL.
    graph.add_edge("analyze_csharp", "plan")
    graph.add_edge("analyze_sql", "plan")
    graph.add_edge("plan", "approve")
    graph.add_edge("migrate", "dispatch")
    graph.add_edge("integrate", END)
    return graph.compile(checkpointer=checkpointer)

"""The LangGraph workflow.

    analyze (parallel) -> plan -> approve (human) -> dispatch -> migrate (parallel) -> dispatch -> ... -> report

`migrate` is a subgraph: retrieve -> generate -> verify -> accept, or reflect and try again.
"""

import operator
from typing import Annotated, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Send, interrupt

from .knowledge import KnowledgeBase
from .models import Generator
from .planner import build_plan, ready_units, upstream
from .policy import violations
from .project import Project
from .tools import Toolbox


def _merge(left: dict, right: dict) -> dict:
    return {**left, **right}


class State(TypedDict, total=False):
    analyses: Annotated[dict[str, dict], _merge]
    plan: list[dict]
    approved: bool
    results: Annotated[dict[str, dict], _merge]


class UnitState(TypedDict, total=False):
    unit: dict
    dependencies: dict[str, dict]  # accepted upstream files: id -> {"target", "code"}
    attempt: int
    notes: list[dict]
    code: str
    notes_for_review: str
    failure: str
    history: Annotated[list[dict], operator.add]
    results: Annotated[dict[str, dict], _merge]


class UnitOutput(TypedDict):
    results: Annotated[dict[str, dict], _merge]


def build_unit_graph(
    project: Project, tools: Toolbox, generator: Generator, knowledge: KnowledgeBase, max_attempts: int
):
    async def retrieve(state: UnitState) -> dict:
        unit = state["unit"]
        query = " ".join([unit["kind"], *(risk["description"] for risk in unit["risks"]), state.get("failure", "")])
        notes = [{"source": note.source, "text": note.text} for note in knowledge.search(query, limit=5)]
        return {"notes": notes, "attempt": state.get("attempt", 0) + 1}

    async def generate(state: UnitState) -> dict:
        candidate = await generator.migrate(
            {
                "unit": state["unit"],
                "attempt": state["attempt"],
                "legacy_source": project.read(state["unit"]["path"]),
                "migrated_dependencies": state["dependencies"],
                "knowledge": state["notes"],
                "previous_code": state.get("code"),
                "history": state.get("history", []),
            }
        )
        return {"code": candidate.code, "notes_for_review": candidate.notes}

    async def check(state: UnitState) -> tuple[bool | None, str, list[str]]:
        """Return (ok, level, details). ok is None when the check could not run."""
        unit, code = state["unit"], state["code"]
        if problems := violations(unit["kind"], code):
            return False, "policy", problems
        dependencies = list(state["dependencies"].values())

        if unit["kind"] == "sql":
            if unit["id"] not in project.sql_checks:
                return None, "not executed", ["No SQL check is configured"]
            result = await tools.call(
                "sandbox",
                "validate_sql",
                setup=[item["code"] for item in dependencies],
                candidate=code,
                checks=project.read(project.sql_checks[unit["id"]]),
            )
            return result["ok"], "executed", result["details"]

        files = {item["target"]: item["code"] for item in dependencies} | {unit["target"]: code}
        result = await tools.call("sandbox", "build_csharp", files=files)
        behavior = project.behavior_checks.get(unit["id"])
        if not result["ok"] or behavior is None:
            return result["ok"], "compiled", result["details"]
        result = await tools.call(
            "sandbox",
            "compare_behavior",
            legacy_files={name: project.read(f"{project.csharp_dir}/{name}") for name in behavior.legacy_files},
            migrated_files=files,
            harness=project.read(behavior.harness),
            cases=project.read(behavior.cases),
        )
        return result["ok"], "behavior" if result["ok"] is not None else "compiled", result["details"]

    async def verify(state: UnitState) -> Command[Literal["reflect", "__end__"]]:
        ok, level, details = await check(state)
        unit, attempt, history = state["unit"], state["attempt"], state.get("history", [])
        failure = "\n".join(details)
        if ok is False and attempt < max_attempts:
            return Command(update={"failure": failure}, goto="reflect")
        if ok is False:
            history = [*history, {"attempt": attempt, "failure": failure, "lesson": ""}]
        elif ok:
            for entry in history:  # the fix is proven now, so later units may reuse the lesson
                knowledge.remember(unit["id"], entry["lesson"])
        result = {
            "status": {True: "passed", None: "needs_review", False: "escalated"}[ok],
            "level": level,
            "details": details,
            "attempts": attempt,
            "history": history,
            "target": unit["target"],
            "code": state["code"],
            "notes": state.get("notes_for_review", ""),
        }
        return Command(update={"results": {unit["id"]: result}}, goto=END)

    async def reflect(state: UnitState) -> dict:
        lesson = await generator.reflect(
            {
                "unit": state["unit"],
                "attempt": state["attempt"],
                "legacy_source": project.read(state["unit"]["path"]),
                "code": state["code"],
                "failure": state["failure"],
            }
        )
        return {"history": [{"attempt": state["attempt"], "failure": state["failure"], "lesson": lesson}]}

    graph = StateGraph(UnitState, output_schema=UnitOutput)
    graph.add_node("retrieve", retrieve)
    graph.add_node("generate", generate)
    graph.add_node("verify", verify)
    graph.add_node("reflect", reflect)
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
        return [Send("analyze", source) for source in project.sources()]

    async def analyze(source: dict) -> dict:
        tool = "analyze_csharp" if source["kind"] == "csharp" else "analyze_tsql"
        analysis = await tools.call("analysis", tool, source=project.read(source["path"]))
        return {"analyses": {source["id"]: analysis | {"kind": source["kind"], "path": source["path"]}}}

    async def plan(state: State) -> dict:
        targets = {unit_id: project.target(unit_id) for unit_id in state["analyses"]}
        return {"plan": build_plan(state["analyses"], targets)}

    async def approve(state: State) -> Command[Literal["dispatch", "__end__"]]:
        approved = interrupt({"question": "Approve this migration plan?", "plan": state["plan"]}) is True
        return Command(update={"approved": approved}, goto="dispatch" if approved else END)

    async def dispatch(state: State) -> Command[Literal["migrate", "dispatch", "__end__"]]:
        results = state.get("results", {})
        ready, blocked = ready_units(state["plan"], results)
        if blocked:
            update = {
                unit["id"]: {
                    "status": "blocked", "level": "none", "attempts": 0, "history": [], "code": "",
                    "target": unit["target"], "details": ["A dependency was not migrated"],
                }
                for unit in blocked
            }  # fmt: skip
            return Command(update={"results": update}, goto="dispatch")
        if not ready:
            return Command(goto=END)
        sends = []
        for unit in ready:
            accepted = {
                name: {"target": results[name]["target"], "code": results[name]["code"]}
                for name in upstream(state["plan"], unit["id"])
            }
            sends.append(Send("migrate", {"unit": unit, "dependencies": accepted}))
        return Command(goto=sends)

    graph = StateGraph(State)
    graph.add_node("analyze", analyze)
    graph.add_node("plan", plan)
    graph.add_node("approve", approve)
    graph.add_node("dispatch", dispatch)
    graph.add_node("migrate", build_unit_graph(project, tools, generator, knowledge, max_attempts))
    graph.add_conditional_edges(START, fan_out_analysis, ["analyze"])
    graph.add_edge("analyze", "plan")
    graph.add_edge("plan", "approve")
    graph.add_edge("migrate", "dispatch")
    return graph.compile(checkpointer=checkpointer)

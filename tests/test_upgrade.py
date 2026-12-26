"""Complete upgrades with real SDKs. They need the images of both versions and skip without them."""

import json
import os
import re
import shutil
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from modernizer import cli
from modernizer.knowledge import KnowledgeBase
from modernizer.models import Usage
from modernizer.runs import RunStore, advance
from modernizer.tools import Toolbox, ToolError
from modernizer.upgrade.assessment import Check
from modernizer.upgrade.fixer import Edit, PackageChange, Proposal
from modernizer.upgrade.graph import build_graph
from modernizer.upgrade.report import describe, evidence
from modernizer.upgrade.workspace import Workspace

from .conftest import LOCAL_FEED, pack

ROOT = Path(__file__).parents[1]
SAMPLE = ROOT / "samples/net6-warehouse"


@pytest.fixture(autouse=True)
def own_package_volume(monkeypatch):
    monkeypatch.setenv("SANDBOX_PACKAGES", "modernizer-test-packages")


async def upgrade(store: RunStore, project: Path, out: Path, target: int, **options) -> tuple[dict, Path]:
    run_id, settings = store.create(project, out, kind="upgrade", target=target, max_attempts=5, **options)
    waiting = await advance(store, run_id)
    assert waiting["status"] == "waiting"
    assert not settings.out.exists(), "nothing may be written before approval"
    return await advance(store, run_id, approve=True), settings.out


async def test_6_to_10_keeps_the_behavior(tmp_path, sdks):
    sdks("6.0", "10.0")
    before = {path: path.read_bytes() for path in SAMPLE.rglob("*") if path.is_file()}
    store = RunStore(tmp_path / "home")
    run, out = await upgrade(store, SAMPLE, tmp_path / "out", 10)
    assert run["outcome"] == "upgraded"
    same = r"It builds and behaves like the old version in 8 output lines of 2 programs\. "
    assert re.fullmatch(same + r"So did 5 changed methods in \d{3} edge cases\.", run["evidence"])
    assert {item["id"] for item in run["assessment"]["findings"]} == {
        "binary-formatter",
        "documents-folder",
        "float-to-integer",
        "span-in-expression",
    }
    # The second recorded answer uses SHA256. The compiler accepts that, but the hashes would be different.
    second = next(entry for entry in run["history"] if entry["attempt"] == 2 and entry["event"] == "kept")
    assert "before: Hash: tM8+QPuj" in second["problems"][0]["message"]
    # The third one is right in all output, but it cannot clone a weight that is no number.
    third = next(entry for entry in run["history"] if entry["attempt"] == 3 and entry["event"] == "kept")
    assert [item["kind"] for item in third["problems"]] == ["edge"]
    assert "WeightInGrams = NaN) | now: threw ArgumentException" in third["problems"][0]["message"]
    assert "HashAlgorithmName.SHA1" in (out / "solution/src/Warehouse/PasswordHasher.cs").read_text()
    assert before == {path: path.read_bytes() for path in SAMPLE.rglob("*") if path.is_file()}, "the original changed"
    assert "SHA1" in store.lessons(store.load(store.list()[0])).read_text()


async def test_6_to_8_and_then_8_to_10(tmp_path, sdks):
    sdks("6.0", "8.0", "10.0")
    store = RunStore(tmp_path / "home")
    first, out = await upgrade(store, SAMPLE, tmp_path / "out", 8)
    assert first["outcome"] == "upgraded"
    assert "no security updates" in first["assessment"]["warning"]
    assert "net8.0" in (out / "solution/Directory.Build.props").read_text()

    second, out = await upgrade(store, out / "solution", tmp_path / "out", 10)
    assert second["assessment"]["source"] == 8
    assert second["outcome"] == "upgraded"
    assert "8 output lines" in second["evidence"]
    assert "sdk:10.0" in (out / "solution/Dockerfile").read_text()


async def test_without_a_model_problems_are_reported(tmp_path, sdks):
    sdks("6.0", "10.0")
    run, out = await upgrade(RunStore(tmp_path / "home"), SAMPLE, tmp_path / "out", 10, model="none")
    assert run["outcome"] == "incomplete"
    assert run["evidence"] == "The upgraded solution does not build."
    assert "SYSLIB0011" in (out / "report.md").read_text()
    assert (out / "upgrade.patch").stat().st_size > 0, "the mechanical changes are useful on their own"


# --- Small solutions, to reach the less common paths


class Scripted:
    """A fixer that returns the given proposals and records what it was asked."""

    def __init__(self, *proposals: Proposal) -> None:
        self.proposals = list(proposals)
        self.requests = []

    async def propose(self, request: dict, source: int) -> tuple[Proposal, Usage]:
        self.requests.append(json.loads(json.dumps(request)))
        return self.proposals.pop(0), Usage(input_tokens=10, output_tokens=1)


def proposal(*edits, read=(), packages=()) -> Proposal:
    return Proposal(
        explanation="Test",
        read=list(read),
        edits=[Edit(file=file, old=old, new=new) for file, old, new in edits],
        packages=[PackageChange(id=name, version=version) for name, version in packages],
    )


def write(root: Path, files: dict[str, str]) -> Path:
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    return root


async def run_graph(tmp_path, project, *, fixer=None, checks=(), lookup=None, target=10, max_attempts=3):
    async def nothing(package: str) -> list[str]:
        return []

    workspace = Workspace.create(project, tmp_path / "work" / "run")
    config = {"configurable": {"thread_id": "test"}, "recursion_limit": 100}
    async with Toolbox("docker", str(tmp_path / "work")) as tools:
        graph = build_graph(
            lambda: workspace,
            tools,
            fixer,
            KnowledgeBase(ROOT / "knowledge/upgrade", None),
            target=target,
            extra_checks=[Check(**check) for check in checks],
            max_attempts=max_attempts,
            lookup=lookup or nothing,
            checkpointer=InMemorySaver(),
        )
        await graph.ainvoke({}, config)
        return await graph.ainvoke(Command(resume=True), config)


CONSOLE = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net8.0</TargetFramework>
    <ImplicitUsings>enable</ImplicitUsings>
  </PropertyGroup>
  <ItemGroup>{items}</ItemGroup>
</Project>
"""


HELPER = 'static class Helper { public static string Text = "ok"; }'


async def test_bad_proposals_are_refused_or_undone(tmp_path, sdks):
    sdks("8.0", "10.0")
    program = (
        "double big = double.Parse(args[0]);\nConsole.WriteLine((int)big);\n"
        "Console.WriteLine(DateTime.Now.Ticks);\nConsole.WriteLine(Helper.Text);\n"
    )
    project = write(
        tmp_path / "app",
        {
            "App.csproj": CONSOLE.format(items=""),
            "Program.cs": program,
            "Helper.cs": 'static class Helper { public static string Text = "ok"; }',
        },
    )
    fixer = Scripted(
        proposal(("Program.cs", "(int)big", "(int)big /**/"), ("App.csproj", "net10.0", "net8.0")),
        proposal(("Helper.cs", '"ok"', '"changed"')),
        proposal(read=["Helper.cs"]),
        proposal(("Program.cs", "(int)big", "big <= int.MaxValue ? (int)big : int.MinValue")),
    )
    state = await run_graph(tmp_path, project, fixer=fixer, checks=[{"project": "App.csproj", "args": ["1e12"]}])

    events = [(entry["attempt"], entry["event"]) for entry in state["history"]]
    assert events == [(1, "rejected"), (2, "proposed"), (2, "undone"), (3, "proposed"), (3, "kept")]
    assert state["outcome"] == "upgraded"
    assert "Helper.cs" not in state["files"], "the harmful change was undone"
    assert (state["usage"]["input_tokens"], state["usage"]["output_tokens"]) == (40, 4)
    assert any("1 of 3 lines change with every run" in text for text in state["baseline"]["unstable"])

    first, *_, last = fixer.requests
    assert "before: -2147483648 | now: 2147483647" in first["problems"][0]["message"]
    assert [note["source"] for note in first["notes"]][0] == "float-to-integer"
    assert "Program.cs" in first["files"] and "Helper.cs" not in first["files"]
    assert "Helper.cs" in last["files"], "the model asked for this file"


async def test_a_file_that_does_not_compile_does_not_cost_the_rest_of_the_fix(tmp_path, sdks):
    sdks("8.0", "10.0")
    project = write(
        tmp_path / "app",
        {
            "App.csproj": CONSOLE.format(items=""),
            "Program.cs": "double big = double.Parse(args[0]);\nConsole.WriteLine((int)big);\n",
            "Helper.cs": HELPER,
        },
    )
    fixed = ("Program.cs", "(int)big", "big <= int.MaxValue ? (int)big : int.MinValue")
    broken = ("Helper.cs", '"ok";', '"ok"; static System.Security.Cryptography.MD5 hash = 1;')
    misfit = ("Program.cs", "(int)small", "0")
    fixer = Scripted(proposal(broken, misfit), proposal(fixed, broken))
    state = await run_graph(tmp_path, project, fixer=fixer, checks=[{"project": "App.csproj", "args": ["1e12"]}])

    events = [(entry["attempt"], entry["event"]) for entry in state["history"]]
    assert events == [(1, "proposed"), (1, "undone"), (2, "proposed"), (2, "kept")]
    assert state["history"][-1]["dropped"] == ["Helper.cs"]
    assert state["history"][-1]["errors"][0]["code"] == "CS0029"
    assert state["outcome"] == "upgraded"
    assert "int.MinValue" in state["files"]["Program.cs"] and "Helper.cs" not in state["files"]
    assert state["review"] == [], "the notes were about changes that are gone"

    (earlier,) = fixer.requests[1]["history"]
    assert earlier["edits"][0]["new"] == broken[2] and earlier["caused"][0]["code"] == "CS0029"
    assert earlier["not_applied"] == [
        "Program.cs: `old` appears 0 times instead of once. Copy it exactly from the current file"
    ]
    assert "MD5 hash = 1" in earlier["caused"][0]["code_line"]
    assert "(int)big" in fixer.requests[1]["known_breaking_changes_in_this_code"][0]["code_line"]


async def test_a_fix_that_trades_one_error_for_another_is_undone(tmp_path, sdks):
    """`MinBy` is also in .NET since version 6. A model passed the class as an argument, and then took that back.

    The rule for such clashes leaves out calls after `?.`, so the model gets this one.
    """
    sdks("3.1", "10.0")
    project = CONSOLE.format(items="").replace("net8.0", "netcoreapp3.1")
    project = project.replace("<ImplicitUsings>enable</ImplicitUsings>", "")
    usings = "using System;\nusing System.Collections.Generic;\nusing System.Linq;\n"
    own = """namespace Extensions
{
    public static class Own
    {
        public static T MinBy<T, TKey>(this IEnumerable<T> items, Func<T, TKey> key) where T : class
            => items.OrderBy(key).FirstOrDefault();
    }
}
"""
    main = """public static class Program
{
    public static void Main()
    {
        Console.WriteLine(new[] { "bbb", "a" }?.MinBy(text => text.Length));
    }
}
"""
    files = {"App.csproj": project, "Own.cs": usings + own, "Program.cs": usings + "using Extensions;\n" + main}
    call = 'new[] { "bbb", "a" }?.MinBy(text => text.Length)'
    wrong = proposal(("Program.cs", "?.MinBy(", "?.MinBy(System.Linq.Enumerable, "))
    right = proposal(("Program.cs", call, 'Own.MinBy(new[] { "bbb", "a" }, text => text.Length)'))
    fixer = Scripted(wrong, right)
    state = await run_graph(tmp_path, write(tmp_path / "app", files), fixer=fixer)

    assert [entry["event"] for entry in state["history"]] == ["proposed", "undone", "proposed", "kept"]
    assert state["outcome"] == "upgraded"
    first, second = fixer.requests
    assert first["problems"][0]["code"] == second["problems"][0]["code"] == "CS0121"
    assert "own-extension-methods" in [note["source"] for note in first["notes"]]
    assert "Linq.Enumerable," in second["history"][0]["caused"][0]["code_line"]
    assert "Linq.Enumerable," not in second["files"]["Program.cs"], "the next attempt starts from the original line"


async def test_a_clash_with_a_new_method_of_dotnet_needs_no_model(tmp_path, sdks):
    """The own `MinBy` returns the last smallest item, so taking the one from .NET would change the output."""
    sdks("3.1", "10.0")
    library = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup><TargetFramework>netcoreapp3.1</TargetFramework></PropertyGroup>
</Project>
"""
    project = CONSOLE.format(items='<ProjectReference Include="../Lib/Lib.csproj" />').replace(
        "net8.0", "netcoreapp3.1"
    )
    usings = "using System;\nusing System.Collections.Generic;\nusing System.Linq;\nusing Extensions;\n"
    own = """namespace Extensions
{
    public static class Own
    {
        public static T MinBy<T, TKey>(this IEnumerable<T> items, Func<T, TKey> key)
            => items.Reverse().OrderBy(key).First();
    }
}
public static class Words
{
    public static string Shortest(string[] words)
        => words.Where(word => word != "").MinBy(word => word.Length);
}
"""
    main = """public static class Program
{
    public static void Main() => Console.WriteLine(Words.Shortest(new[] { "bb", "a", "b" }) + Last(new[] { 1, 3, 5 }));
    public static int Last(int[] numbers) => numbers.MinBy(number => number / 10);
}
"""
    files = {"Lib/Lib.csproj": library, "Lib/Own.cs": usings + own}
    files |= {"App/App.csproj": project, "App/Program.cs": usings + main}
    state = await run_graph(tmp_path, write(tmp_path / "app", files))

    assert (state["outcome"], state["problems"], state["attempt"]) == ("upgraded", [], 0)
    assert 'Own.MinBy(words.Where(word => word != ""), word => word.Length)' in state["files"]["Lib/Own.cs"]
    assert "=> Own.MinBy(numbers, number => number / 10);" in state["files"]["App/Program.cs"], (
        "found in the second build"
    )
    assert {note["file"] for note in describe(state)["assessment"]["changes"]} >= {"Lib/Own.cs", "App/Program.cs"}
    assert re.search(r"So did 2 changed methods in \d+ edge cases", evidence(state))


ZOO = """using System.Globalization;
namespace Zoo;
public interface IClock { DateTime Now { get; } }
public class FixedClock : IClock { public DateTime Now => new(2024, 2, 29); }
public record Item(string Name, List<double> Prices, Item? Parent);
public class Shop
{
    private readonly IClock _clock;
    public Shop(IClock clock) { _clock = clock; }
    public int Count { get; private set; }
    public string Day => /**/ _clock.Now.AddDays(Count).ToString("d", CultureInfo.InvariantCulture);
    public void Add(int number) { Count += /**/ number; }
    private static double Sum(Item item) => /**/ item.Prices.Sum();
    public bool TryRead(string text, out int value) => /**/ int.TryParse(text, out value);
    public async Task<string> Later(string text) { await Task.Yield(); return /**/ text.Trim(); }
    public static string[] Split(string text) => /**/ text.Split(',');
    public static long Endless(long n) { while (n == 2) { } return /**/ n; }
    public static int Deep(int n) => n == 100 ? Deep(n) + 1 : /**/ n;
    public static int Exit(int n) { if (n == 100) Environment.Exit(3); return /**/ n; }
    public static int Boundary(int n) => /**/ n > 7331 ? 1 : 0;
    public static Guid Random() => /**/ Guid.NewGuid();
    public static T Same<T>(T value) => /**/ value;
    public static bool Send(HttpClient client) => /**/ client != null;
    public static int Untouched(int n) => n;
}
"""


async def test_changed_methods_are_called_with_edge_cases(tmp_path, sdks):
    """The first fix makes the output right again and changes four other results on the way."""
    sdks("8.0", "10.0")
    project = write(
        tmp_path / "app",
        {
            "App.csproj": CONSOLE.format(items=""),
            "Program.cs": "Console.WriteLine(Cast.ToInt(double.Parse(args[0])));\n",
            "Cast.cs": "public static class Cast\n{\n    public static int ToInt(double value) => (int)value;\n}\n",
            "Zoo.cs": ZOO,
        },
    )
    wrong = {
        "/**/ number": "Math.Max(number, 0)",
        "/**/ int.TryParse(text, out value)": "int.TryParse(text, NumberStyles.Any, null, out value)",
        "/**/ text.Split(',')": "text.Split(',', StringSplitOptions.RemoveEmptyEntries)",
        "/**/ n > 7331": "n >= 7331",
    }
    changed = ZOO
    for old, new in wrong.items():
        changed = changed.replace(old, new)
    changed = re.sub(r"/\*\*/ ([^;]+);", r"(\1);", changed)
    first = proposal(
        ("Cast.cs", "(int)value", "value > int.MaxValue ? int.MinValue : (int)value"), ("Zoo.cs", ZOO, changed)
    )
    second = proposal(
        (
            "Cast.cs",
            "value > int.MaxValue ? int.MinValue",
            "!(value is >= int.MinValue and <= int.MaxValue) ? int.MinValue",
        ),
        ("Zoo.cs", changed, ZOO),
    )
    fixer = Scripted(first, second)
    state = await run_graph(
        tmp_path, project, fixer=fixer, max_attempts=1, checks=[{"project": "App.csproj", "args": ["1e12"]}]
    )

    asked = "\n".join(item["message"] for item in fixer.requests[1]["problems"])
    assert {item["kind"] for item in fixer.requests[1]["problems"]} == {"edge"}
    assert "Cast.ToInt(NaN) before: -2147483648 | now: 0" in asked
    assert 'Add(-1) before: null, object is now Shop(Count = -1, Day = "02/28/2024") | now: null' in asked
    assert 'TryRead("1,5", out) before: false, argument is now 0 | now: true, argument is now 15' in asked
    assert 'Shop.Split("a,b,,c") before: ["a", "b", "", "c"] | now: ["a", "b", "c"]' in asked
    assert "Shop.Boundary(7331) before: 0 | now: 1" in asked, "the numbers in the code are tried too"
    assert len(fixer.requests[1]["problems"]) == 5, "the other methods still do the same"

    originals = fixer.requests[1]["original_files_with_the_right_results"]
    assert set(originals) == {"Cast.cs", "Zoo.cs"} and "=> (int)value;" in originals["Cast.cs"]
    assert "original_files_with_the_right_results" not in fixer.requests[0]

    # The second attempt is an extra one, because only one was allowed.
    history = {entry["attempt"]: entry for entry in state["history"] if entry["event"] == "kept"}
    assert [len(history[attempt]["problems"]) for attempt in (1, 2)] == [5, 0]
    assert re.search(r"So did 1 changed method in \d+ edge cases\.$", evidence(state))


async def test_methods_that_cannot_be_probed_are_named(tmp_path, sdks):
    sdks("8.0", "10.0")
    files = {
        "App.csproj": CONSOLE.format(items=""),
        "Program.cs": "Console.WriteLine((int)double.Parse(args[0]));\n",
        "Zoo.cs": ZOO,
    }
    fix = "double.Parse(args[0]) is var big && big <= int.MaxValue ? (int)big : int.MinValue"
    changed = re.sub(r"/\*\*/ ([^;]+);", r"(\1);", ZOO)
    fixer = Scripted(proposal(("Program.cs", "(int)double.Parse(args[0])", fix), ("Zoo.cs", ZOO, changed)))
    checks = [{"project": "App.csproj", "args": ["1e12"]}]
    state = await run_graph(tmp_path, write(tmp_path / "app", files), fixer=fixer, checks=checks)
    assert state["problems"] == [], "calls that hang or end the program do the same in both versions"
    assert state["edges"]["methods"] == 10
    assert sorted(state["edges"]["left_out"]) == [
        "Edge cases of Program, because it is the start of the program",
        "Edge cases of Shop.Random, because no call gave a result that can be compared",
        "Edge cases of Shop.Same, because it is generic",
        "Edge cases of Shop.Send, because it needs a value of the type HttpClient, which cannot be made up",
    ]


@pytest.mark.parametrize("source", ["2.1", "3.1", "framework"])
async def test_edge_cases_run_on_old_versions(tmp_path, sdks, source):
    """The program that calls the methods must also compile with old SDKs, and run on Mono."""
    sdks(source, "10.0")
    names = {"2.1": "netcoreapp2.1", "3.1": "netcoreapp3.1", "framework": "net48"}
    text = CONSOLE.format(items="").replace("net8.0", names[source])
    text = text.replace("<ImplicitUsings>enable</ImplicitUsings>", "")
    code = """using System;
public static class Program
{
    public static void Main() { Console.WriteLine(Grams(1e12)); }
    public static int Grams(double weight) { return (int)weight; }
}
"""
    project = write(tmp_path / "app", {"App.csproj": text, "Program.cs": code})
    fix = proposal(("Program.cs", "return (int)weight", "return weight > int.MaxValue ? int.MinValue : (int)weight"))
    state = await run_graph(tmp_path, project, fixer=Scripted(fix, proposal(), proposal()), max_attempts=1)
    (problem,) = state["problems"]
    assert problem["kind"] == "edge", state["edges"]
    assert "Program.Grams(NaN) before: -2147483648 | now: 0" in problem["message"]
    assert "-1.0" not in problem["message"], "ordinary numbers have the same text in every version"


async def test_a_fix_that_is_already_in_the_file_is_not_an_attempt_at_the_rest(tmp_path, sdks):
    sdks("8.0", "10.0")
    program = (
        "double big = double.Parse(args[0]);\nConsole.WriteLine((int)big);\n"
        "var salt = new byte[8];\n"
        'using var derive = new System.Security.Cryptography.Rfc2898DeriveBytes("a", salt, 10,'
        " System.Security.Cryptography.HashAlgorithmName.SHA1);\nConsole.WriteLine(derive.GetBytes(1)[0]);\n"
    )
    project = write(tmp_path / "app", {"App.csproj": CONSOLE.format(items=""), "Program.cs": program})
    fixed = proposal(("Program.cs", "(int)big", "(big > int.MaxValue ? int.MinValue : 1)"))
    fixer = Scripted(fixed, fixed, fixed)
    state = await run_graph(tmp_path, project, fixer=fixer, checks=[{"project": "App.csproj", "args": ["1e12"]}])

    assert [entry["event"] for entry in state["history"]] == ["proposed", "kept", "rejected", "rejected"]
    first, second, third = fixer.requests
    assert [note["id"] for note in first["known_breaking_changes_in_this_code"]] == ["float-to-integer"]
    assert "float-to-integer" not in str(second["known_breaking_changes_in_this_code"]), "it is solved"
    assert [request["repeats"] for request in fixer.requests] == [0, 0, 1]
    assert "already in the file" in third["history"][1]["why"][0] and "edits" not in third["history"][1]


def package(folder: Path, version: str) -> None:
    """A package that defines a constant, so that a program can show which version it got."""
    name = "Microsoft.Extensions.Acme"
    properties = f"<DefineConstants>$(DefineConstants);ACME_{version.split('.')[0]}</DefineConstants>"
    props = f"<Project><PropertyGroup>{properties}</PropertyGroup></Project>"
    pack(folder, name, version, {f"build/{name}.props": props})


async def test_packages_are_updated_and_restored(tmp_path, sdks):
    sdks("8.0", "10.0")
    project = write(
        tmp_path / "app",
        {
            "App.csproj": CONSOLE.format(
                items='<PackageReference Include="Microsoft.Extensions.Acme" Version="8.0.1" />'
            ),
            "nuget.config": LOCAL_FEED,
            "Program.cs": '#if ACME_8\nConsole.WriteLine("eight");\n#elif ACME_10\nConsole.WriteLine("ten");\n#endif\n',
        },
    )
    for version in ("8.0.1", "10.0.0"):
        package(project / "feed", version)
    checks = [{"project": "App.csproj"}]

    async def lookup(name: str) -> list[str]:
        assert name.lower() == "microsoft.extensions.acme"
        return ["8.0.1", "10.0.0", "10.0.7"]  # the feed does not have the newest one

    fixer = Scripted(
        proposal(packages=[("Unknown.Package", "1.0.0")]),
        proposal(packages=[("Microsoft.Extensions.Acme", "99.0.0")]),
        proposal(packages=[("Microsoft.Extensions.Acme", "10.0.0")]),
    )
    state = await run_graph(tmp_path, project, fixer=fixer, checks=checks, lookup=lookup)
    assert state["assessment"]["packages"] == {"Microsoft.Extensions.Acme": {"from": "8.0.1", "to": "10.0.7"}}
    assert fixer.requests[0]["problems"][0]["code"] in ("NU1102", "NU1103", "NU1603")
    reasons = [entry["reasons"][0] for entry in state["history"] if entry["event"] == "rejected"]
    assert "does not use this package" in reasons[0] and "does not exist" in reasons[1]
    assert 'Version="10.0.0"' in state["files"]["App.csproj"]
    # The output shows that the new package was used, and the tool reports that difference.
    assert state["built"] and "before: eight | now: ten" in state["problems"][0]["message"]


async def test_a_package_cannot_smuggle_commands_into_a_project(tmp_path, sdks):
    sdks("8.0", "10.0")
    files = {
        "App.csproj": CONSOLE.format(items='<PackageReference Include="Microsoft.Extensions.Acme" Version="8.0.1" />'),
        "nuget.config": LOCAL_FEED,
        "Program.cs": "#if ACME_10\nBroken();\n#endif\nConsole.WriteLine();\n",
    }
    project = write(tmp_path / "app", files)
    for version in ("8.0.1", "10.0.0"):
        package(project / "feed", version)

    async def lookup(name: str) -> list[str] | None:
        return ["8.0.1", "10.0.0"] if name == "Microsoft.Extensions.Acme" else None  # NuGet does not answer

    attack = '1.0" /><Target Name="X" BeforeTargets="Restore"><Exec Command="id" /></Target><X Y="'
    fixer = Scripted(
        proposal(packages=[("Microsoft.Extensions.Acme", attack)]),
        proposal(packages=[("Microsoft.Extensions.Other", attack)]),
        proposal(packages=[("Contoso.Helpers", "1.0.0")]),
    )
    state = await run_graph(tmp_path, project, fixer=fixer, lookup=lookup)
    reasons = [entry["reasons"][0] for entry in state["history"] if entry["event"] == "rejected"]
    assert ["Not a valid" in reasons[0], "Not a valid" in reasons[1]] == [True, True]
    assert "Only packages from Microsoft" in reasons[2]
    assert "Exec" not in state["files"]["App.csproj"]


async def test_a_library_without_tests_is_only_compiled(tmp_path, sdks):
    sdks("8.0", "10.0")
    library = CONSOLE.format(items="").replace("<OutputType>Exe</OutputType>", "")
    project = write(tmp_path / "lib", {"src/Lib.csproj": library, "src/A.cs": "public class A { }"})
    state = await run_graph(tmp_path, project)
    assert state["outcome"] == "upgraded"
    assert evidence(state) == "It builds. Behavior was NOT compared, because there are no tests or checks."


WEB = """<Project Sdk="Microsoft.NET.Sdk.Web">
  <PropertyGroup><TargetFramework>net8.0</TargetFramework><ImplicitUsings>enable</ImplicitUsings></PropertyGroup>
</Project>
"""


async def test_web_apps_are_called_even_without_configuration(tmp_path, sdks):
    sdks("8.0", "10.0")
    api = (
        "var app = WebApplication.Create(args);\n"
        'app.MapGet("/", () => new { size = (int)double.Parse("1e12") });\n'
        'app.MapPost("/double", (Order order) => new { total = order.Amount * 2 });\n'
        "app.Run();\nrecord Order(int Amount);\n"
    )
    needs_database = 'throw new Exception("no database");'
    project = write(
        tmp_path / "app",
        {
            "Api/Api.csproj": WEB,
            "Api/Program.cs": api,
            "Admin/Admin.csproj": WEB,
            "Admin/Program.cs": needs_database,
            "Orders/Orders.csproj": WEB,
            "Orders/Program.cs": api,
        },
    )
    post = {"method": "POST", "path": "/double", "body": {"amount": 21}}
    state = await run_graph(tmp_path, project, checks=[{"project": "Orders", "requests": [post]}])
    outputs = {item["name"]: item["lines"] for item in state["baseline"]["outputs"].values()}
    assert outputs["Orders"] == ['POST /double => 200 application/json; charset=utf-8 {"total":42}']
    assert outputs["Api/Api.csproj"] == ['GET / => 200 application/json; charset=utf-8 {"size":-2147483648}']
    assert "Admin/Admin.csproj" not in outputs, "an app that does not start here proves nothing"
    (problem,) = state["problems"]
    assert '"size":-2147483648} | now: GET / => 200' in problem["message"]


async def test_endless_output_does_not_harm_the_tool(tmp_path, sdks):
    sdks("8.0", "10.0")
    files = {
        "Loop/Loop.csproj": CONSOLE.format(items=""),
        "Loop/Program.cs": "while (true) { Console.WriteLine(new string('x', 1000)); }",
        "Good/Good.csproj": CONSOLE.format(items=""),
        "Good/Program.cs": 'Console.WriteLine("fine");',
    }
    checks = [{"project": "Loop"}, {"project": "Good"}]
    state = await run_graph(tmp_path, write(tmp_path / "app", files), checks=checks)
    assert state["baseline"]["unstable"] == ["Loop did not finish, or printed without end"]
    assert state["outcome"] == "upgraded"
    assert evidence(state) == "It builds and behaves like the old version in 1 output line of 1 program."


async def test_a_solution_that_is_already_broken_is_not_upgraded(tmp_path, sdks):
    sdks("8.0", "10.0")
    project = write(tmp_path / "app", {"App.csproj": CONSOLE.format(items=""), "Program.cs": "Broken();"})
    state = await run_graph(tmp_path, project)
    assert state["outcome"] == "baseline_failed"
    assert state["problems"][0]["code"] == "CS0103"


NET8 = "<TargetFramework>net8.0</TargetFramework>"


@pytest.mark.parametrize(
    ("files", "message"),
    [
        ({"A.vbproj": "<Project><TargetFrameworkVersion>v4.8</TargetFrameworkVersion></Project>"}, "can be converted"),
        ({"A.csproj": "<TargetFramework>netstandard2.0</TargetFramework>"}, "work with every version"),
        ({"A.csproj": "<TargetFramework>net10.0</TargetFramework>"}, "Nothing to upgrade"),
        ({"readme.txt": ""}, "Nothing to upgrade"),
        (
            {"A.csproj": NET8 + '<ProjectReference Include="..\\B\\B.csproj" />'},
            "parent folder.* A.csproj refers to ../B/B",
        ),
        ({"A.csproj": NET8, "upgrade.json": '{"checks": [{"project": "Gone"}]}'}, "does not exist: Gone"),
        ({"A.csproj": NET8, "A.sln": "", "B.sln": ""}, "Several solutions found"),
    ],
)
async def test_unsuitable_folders_are_explained(tmp_path, sdks, files, message):
    sdks("8.0", "10.0")
    with pytest.raises(BaseException) as caught:
        await run_graph(tmp_path, write(tmp_path / "app", files))
    error = caught.value
    while isinstance(error, BaseExceptionGroup):
        error = error.exceptions[0]
    assert re.search(message, str(error))


# --- Every old version

CLASSIC = """using System;
using System.Globalization;

public static class Program
{
    public static void Main()
    {
        double price = double.Parse("2.675", CultureInfo.InvariantCulture);
        Console.WriteLine(price.ToString("F2", CultureInfo.InvariantCulture));
        Console.WriteLine((int)(price * 1e12));
        Console.WriteLine((byte)(price * 1000));
        Console.WriteLine(new DateTime(2020, 1, 31));
    }
}
"""


@pytest.mark.parametrize(
    ("source", "target", "changed"),
    [
        ("2.1", 10, ["2.68 | now: 2.67", "-2147483648 | now: 2147483647", "1/31/20 12:00:00 AM | now: 1/31/2020"]),
        ("3.1", 8, []),
        ("5.0", 10, ["-2147483648 | now: 2147483647"]),
        ("7.0", 9, ["-2147483648 | now: 2147483647"]),
        ("9.0", 10, []),
        ("9.0", 11, ["115 | now: 255"]),
        ("10.0", 11, ["115 | now: 255"]),
    ],
)
async def test_differences_between_versions_are_found(tmp_path, sdks, source, target, changed):
    sdks(source, f"{target}.0")
    name = f"netcoreapp{source}" if source < "5" and len(source) == 3 else f"net{source}"
    text = CONSOLE.format(items="").replace("net8.0", name).replace("<ImplicitUsings>enable</ImplicitUsings>", "")
    project = write(tmp_path / "app", {"App.csproj": text, "Program.cs": CLASSIC})
    state = await run_graph(tmp_path, project, target=target)
    message = state["problems"][0]["message"] if state["problems"] else ""
    assert message.count("before: ") == len(changed)
    assert all(difference in message for difference in changed)
    assert state["assessment"]["programs"][0]["auto"], "a console program is tried without being asked for"
    expected = {"number-rounding", "float-to-integer", "small-integers"}
    found = {item["id"] for item in state["assessment"]["findings"]}
    assert found <= expected and (found or not changed)


async def test_an_old_web_application(tmp_path, sdks):
    sdks("2.1", "10.0")
    web = WEB.replace("net8.0", "netcoreapp2.1").replace("<ImplicitUsings>enable</ImplicitUsings>", "")
    metapackage = '  <ItemGroup><PackageReference Include="Microsoft.AspNetCore.App" /></ItemGroup>\n</Project>'
    controller = """using Microsoft.AspNetCore; using Microsoft.AspNetCore.Builder; using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc; using Microsoft.Extensions.DependencyInjection;
public class Startup {
    public void ConfigureServices(IServiceCollection services) {
        services.AddMvc().AddApplicationPart(typeof(Startup).Assembly);
    }
    public void Configure(IApplicationBuilder app, IHostingEnvironment environment) { app.UseMvc(); }
}
public class Program {
    public static void Main(string[] args) => WebHost.CreateDefaultBuilder(args).UseStartup<Startup>().Build().Run();
}
public class HomeController : Controller { [HttpGet("/")] public object Get() => new { Price = 10m }; }
"""
    project = write(tmp_path / "app", {"Web.csproj": web.replace("</Project>", metapackage), "Program.cs": controller})
    fixer = Scripted(
        proposal(("Program.cs", "AddMvc()", "AddMvc(options => options.EnableEndpointRouting = false)")),
        proposal(("Program.cs", "Price = 10m", "Price = 10.0m")),
    )
    state = await run_graph(tmp_path, project, fixer=fixer, max_attempts=2)
    first, second = fixer.requests
    assert "now: GET / => no response" in first["problems"][0]["message"]
    assert "Endpoint Routing does not support" in first["problems"][0]["message"], "the log says why"
    assert {"mvc-routing", "mvc-json"} <= {note["source"] for note in first["notes"]}
    assert "PackageReference" not in state["files"]["Web.csproj"]
    assert '{"price":10.0} | now: GET / => 200' in second["problems"][0]["message"]
    assert not state["problems"] or state["problems"][0]["kind"] == "obsolete"


async def test_an_sdk_that_does_not_exist_any_more_is_replaced_by_the_next(tmp_path, sdks):
    sdks("3.1", "10.0")
    text = (
        CONSOLE.format(items="")
        .replace("net8.0", "netcoreapp3.0")
        .replace("<ImplicitUsings>enable</ImplicitUsings>", "")
    )
    state = await run_graph(tmp_path, write(tmp_path / "app", {"App.csproj": text, "Program.cs": CLASSIC}))
    if state["outcome"] == "baseline_failed" and "nuget.org" in str(state["problems"]):
        pytest.skip("needs reference assemblies from NuGet")
    assert "ran on .NET Core 3.1, because there is no image for .NET Core 3.0" in state["baseline"]["note"]
    assert "-2147483648 | now: 2147483647" in state["problems"][0]["message"]


# --- .NET Framework

FRAMEWORK_SAMPLE = ROOT / "samples/net48-invoices"
# The SDK downloads Microsoft's reference assemblies to build for .NET Framework, unless the image contains them.
FRAMEWORK_FEED = """<configuration>
  <packageSources><clear />
    <add key="local" value="feed" /><add key="nuget.org" value="https://api.nuget.org/v3/index.json" />
  </packageSources>
  <packageSourceMapping>
    <packageSource key="local"><package pattern="System.*" /></packageSource>
    <packageSource key="nuget.org"><package pattern="Microsoft.*" /></packageSource>
  </packageSourceMapping>
</configuration>"""


def old_format(body: str, kind: str = "Library", properties: str = "") -> str:
    return f"""<Project ToolsVersion="15.0" xmlns="http://schemas.microsoft.com/developer/msbuild/2003">
  <PropertyGroup><OutputType>{kind}</OutputType><TargetFrameworkVersion>v4.7.2</TargetFrameworkVersion>{properties}
  </PropertyGroup><ItemGroup>{body}</ItemGroup>
  <Import Project="$(MSBuildToolsPath)\\Microsoft.CSharp.targets" />
</Project>
"""


async def test_a_framework_solution_moves_to_modern_net(tmp_path, sdks, configuration_manager, without_nuget):
    sdks("framework", "10.0")
    project = tmp_path / "invoices"
    shutil.copytree(FRAMEWORK_SAMPLE, project)
    (project / "nuget.config").write_text(FRAMEWORK_FEED)
    name = "System.Configuration.ConfigurationManager"
    pack(project / "feed", name, "10.0.0", {f"lib/net8.0/{name}.dll": configuration_manager})
    store = RunStore(tmp_path / "home")
    run, out = await upgrade(store, project, tmp_path / "out", 10)
    assert run["outcome"] == "upgraded", run["problems"]
    assert run["evidence"] == (
        "It builds and behaves like the old version in 12 output lines of 1 program. "
        "But 3 changed methods gave other results in edge cases."
    )
    # The recorded fixes repair the output, but numbers are still rounded in the new way elsewhere.
    names = {item["message"].partition(" was changed")[0] for item in run["problems"]}
    assert names == {"Exporter.Encode", "Exporter.Export", "Money.Label"}
    assert {"delegate-begin-invoke", "code-pages", "number-format", "number-rounding"} == {
        item["id"] for item in run["assessment"]["findings"]
    }
    problems = {entry["attempt"]: entry["problems"] for entry in run["history"] if entry["event"] == "kept"}
    assert "NotSupportedException" in problems[1][0]["message"]
    assert "8A-69-6D" in problems[2][0]["message"], "Latin1 loses the first letter of Šimek"
    assert "3.927 | now: Total: EUR 3.9269999999999996" in problems[3][0]["message"]
    assert "Mono" in (out / "report.md").read_text()


async def test_a_web_application_stays_and_keeps_working_with_its_libraries(tmp_path, sdks):
    sdks("framework", "10.0")
    web = "<ProjectTypeGuids>{349c5851-65df-11da-9384-00065b846f21}</ProjectTypeGuids>"
    files = {
        "Web/Web.csproj": old_format('<ProjectReference Include="..\\Core\\Core.csproj" />', properties=web),
        "Core/Core.csproj": old_format('<Compile Include="Core.cs" />'),
        "Core/Core.cs": "public static class Core { public static int Two() { return 2; } }",
        "Tool/Tool.csproj": old_format(
            '<Compile Include="Tool.cs" /><ProjectReference Include="..\\Core\\Core.csproj" />', "Exe"
        ),
        "Tool/Tool.cs": "class Tool { static void Main() { System.Console.WriteLine(Core.Two()); } }",
    }
    state = await run_graph(tmp_path, write(tmp_path / "app", files))
    assert state["outcome"] == "upgraded", state["problems"]
    assert "Web/Web.csproj" not in state["files"]
    assert "<TargetFrameworks>net472;net10.0</TargetFrameworks>" in state["files"]["Core/Core.csproj"]
    assert evidence(state) == "It builds and behaves like the old version in 1 output line of 1 program."


async def test_output_can_be_recorded_on_the_old_system(tmp_path, sdks):
    sdks("framework", "10.0")
    vendor = '<Reference Include="Vendor"><HintPath>..\\lib\\Vendor.dll</HintPath></Reference>'
    files = {
        "App/App.csproj": old_format(f'<Compile Include="App.cs" />{vendor}', "Exe"),
        "App/App.cs": "class App { static void Main() {\n#if NETFRAMEWORK\n    Vendor.Run();\n#endif\n"
        "    System.Console.WriteLine(2.0 / 3);\n} }",
        "recorded.txt": "0.666666666666667\r\n",
    }
    project = write(tmp_path / "app", files)
    state = await run_graph(tmp_path, project, checks=[{"project": "App", "expected": "recorded.txt"}])
    assert "Not all of the old version builds on Linux" in state["baseline"]["note"]
    assert "0.666666666666667 | now: 0.6666666666666666" in state["problems"][0]["message"]
    assert any("is expected at ..\\lib\\Vendor.dll" in item["text"] for item in state["assessment"]["manual"])


async def test_the_sandbox_only_reads_its_own_workspaces(tmp_path, docker_sandbox):
    async with Toolbox("docker", str(tmp_path / "work")) as tools:
        for folder in ("/etc", str(tmp_path), str(tmp_path / "work/../..")):
            with pytest.raises(ToolError, match="Not a workspace"):
                await tools.call(
                    "sandbox", "run_solution", workspace=folder, version="10.0", targets=[], tests=[], programs=[]
                )


async def test_without_a_package_source_the_model_is_not_asked(tmp_path, sdks):
    sdks("8.0", "10.0")
    items = '<PackageReference Include="Newtonsoft.Json" Version="1.2.3-missing" />'
    feed = '<configuration><packageSources><clear /><add key="down" value="https://127.0.0.1:9/index.json" />'
    project = write(
        tmp_path / "app",
        {
            "App.csproj": CONSOLE.format(items=items),
            "Program.cs": "",
            "nuget.config": f"{feed}</packageSources></configuration>",
        },
    )
    fixer = Scripted()
    # The MCP connection wraps every error in groups.
    with pytest.RaisesGroup(pytest.RaisesExc(ToolError, match="could not be downloaded"), flatten_subgroups=True):
        await run_graph(tmp_path, project, fixer=fixer)


def test_a_missing_image_is_explained(tmp_path, monkeypatch, capsys, docker_sandbox):
    monkeypatch.setenv("SANDBOX_SDK_IMAGE", "modernizer/missing:{version}")
    monkeypatch.setattr(cli, "HOME", tmp_path / "home")
    monkeypatch.setattr("sys.argv", ["modernizer", "upgrade", str(SAMPLE), "--out", str(tmp_path / "out"), "--yes"])
    with pytest.raises(SystemExit) as stopped:
        cli.main()
    assert stopped.value.code == 2
    assert "docker pull modernizer/missing:6.0" in capsys.readouterr().err


@pytest.mark.skipif(not os.environ.get("MODERNIZER_ONLINE_TESTS"), reason="downloads xUnit from NuGet")
async def test_real_unit_tests_are_compared(tmp_path, sdks):
    sdks("8.0", "10.0")
    packages = (
        '<PackageReference Include="Microsoft.NET.Test.Sdk" Version="17.14.1" />'
        '<PackageReference Include="xunit" Version="2.9.3" />'
        '<PackageReference Include="xunit.runner.visualstudio" Version="3.1.4" />'
    )
    project = write(
        tmp_path / "app",
        {
            "Tests.csproj": CONSOLE.format(items=packages).replace("<OutputType>Exe</OutputType>", ""),
            "Tests.cs": "using Xunit;\npublic class T {\n"
            "    static double Big = 1e12;\n"
            "    [Fact] public void Stable() => Assert.Equal(4, 2 + 2);\n"
            "    [Fact] public void Overflow() => Assert.Equal(int.MinValue, (int)Big);\n"
            "    [Fact] public void Red() => Assert.True(false);\n}\n",
        },
    )
    state = await run_graph(tmp_path, project)
    assert state["baseline"]["tests"] == {"T.Stable": "Passed", "T.Overflow": "Passed"}
    assert state["baseline"]["failing"] == ["T.Red"]
    assert ["T.Overflow passed before and fails now" in item["message"] for item in state["problems"]] == [True]

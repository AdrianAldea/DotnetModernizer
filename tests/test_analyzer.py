"""The Roslyn analyzer. All projects share one run, because each start takes several seconds."""

import asyncio
from pathlib import Path

import pytest

from modernizer.tools import Toolbox

SAMPLE = Path(__file__).parents[1] / "samples/legacy-orders/src"

FILES = {
    # Types that use each other
    "Parent.cs": "public class Parent { public Child First; }",
    "Child.cs": "public class Child { public Parent Owner; }",
    # Parts of one type
    "Split1.cs": "public partial class Split { }",
    "Split2.cs": "public partial class Split { private int _x; }",
    # A property that only shares the name of a type
    "Unrelated.cs": "public class Unrelated { public string Parent { get; set; } }",
    # Dependencies without the type's name in the source
    "Extensions.cs": "public static class Extensions { public static int Twice(this int x) => x * 2; }",
    "UsesExtension.cs": "public class UsesExtension { public int Run() => 4.Twice(); }",
    "Broken.cs": "public class Broken { public void }",
    "Risks.cs": """
using System;
using System.Collections;
public class Risks
{
    const string Constant = "SELECT 1 " + "FROM t";
    string Injected(int id) { return "SELECT * FROM t WHERE id = " + id; }
    decimal Divided(int a, int b) { return a / b; }
    double FineDivision(double a, int b) { return a / b; }
    decimal Rounded(decimal a) { return Math.Round(a, 2); }
    decimal Explicit(decimal a) { return Math.Round(a, 2, MidpointRounding.ToEven); }
    int Converted(double a) { return Convert.ToInt32(a); }
    DateTime Clock() { return DateTime.Now; }
    void Quiet() { try { Clock(); } catch { } }
    decimal Parsed(string s) { return decimal.Parse(s); }
}
""",
    "NoRisks.cs": """
using System;
using System.Globalization;
public class NoRisks
{
    const string Constant = "SELECT 1 " + "FROM t";
    int Divided(int a, int b) { return a / b; }
    decimal Rounded(decimal a) { return Math.Round(a, 2, MidpointRounding.ToEven); }
    decimal Parsed(string s) { return decimal.Parse(s, CultureInfo.InvariantCulture); }
    string Text(int id) { return "Selected " + id; }
}
""",
}


@pytest.fixture(scope="module")
def found(analyze):
    return analyze(FILES)


@pytest.mark.parametrize(
    ("file", "expected"),
    [
        ("Parent.cs", ["Child.cs"]),
        ("Child.cs", ["Parent.cs"]),
        ("Split1.cs", ["Split2.cs"]),
        ("Unrelated.cs", []),
        ("UsesExtension.cs", ["Extensions.cs"]),
    ],
)
def test_dependencies_are_real_symbols(found, file, expected):
    assert found[file]["dependsOn"] == expected


def test_risks_are_found_with_their_lines(found):
    risks = {risk["id"]: risk["line"] for risk in found["Risks.cs"]["risks"]}
    assert risks == {
        "sql-concatenation": 7,
        "integer-division": 8,
        "implicit-rounding": 10,
        "convert-rounding": 12,
        "local-time": 13,
        "swallowed-exception": 14,
        "culture-parsing": 15,
    }


def test_safe_code_has_no_risks(found):
    assert found["NoRisks.cs"]["risks"] == []


def test_syntax_errors_are_reported(found):
    assert found["Broken.cs"]["parseErrors"] is True
    assert found["Parent.cs"]["parseErrors"] is False


def test_public_api_and_unresolved_framework_types(analyze):
    sample = analyze({path.name: path.read_text() for path in SAMPLE.glob("*.cs")})
    assert (
        "PricingCalculator: decimal CalculateTotal(Order order, Customer customer)"
        in (sample["PricingCalculator.cs"]["api"])
    )
    service = {risk["id"] for risk in sample["OrderService.cs"]["risks"]}
    assert service == {"configuration-manager", "httpcontext", "culture-parsing"}


# --- Code that behaves differently in newer versions

CHANGED = """using System.Data.Common; using System.Diagnostics; using System.Linq.Expressions; using System.Text;
class A {
    double d; float f; string s; int[] ids; Func<int, int> work; Thread t;
    object M(string[] args) => new object[] {
        d.ToString(),                           // number-format
        "x" + d,                                // number-format
        $"{f}",                                 // number-format
        d.ToString("F2"),                       // number-rounding
        $"{d:0.00}",                            // number-rounding
        (int)d,                                 // float-to-integer
        (byte)d,                                // small-integers
        (decimal)f,                             // decimal-conversion
        Convert.ToDecimal(d),                   // decimal-conversion
        Math.Round(d, 2),                       // double-rounding
        Encoding.GetEncoding(1252),             // code-pages
        Encoding.GetEncoding("windows-1250"),   // code-pages
        Encoding.Default,                       // default-encoding
        work.BeginInvoke(1, null, null),        // delegate-begin-invoke
        AppDomain.CreateDomain("a"),            // app-domains
        Process.Start("a.pdf"),                 // process-start
        new ProcessStartInfo("a.pdf"),          // process-start
        Thread.CurrentPrincipal,                // current-principal
        DbProviderFactories.GetFactory("a"),    // db-provider-factories
        s.GetHashCode(),                        // string-hash
        string.Compare(s, "a"),                 // text-order
        s.CompareTo("a"),                       // text-order
        s.IndexOf("a"),                         // culture-search
        Environment.SpecialFolder.MyDocuments,  // documents-folder
        (Expression<Func<int, bool>>)(id => ids.Contains(id)), // span-in-expression
    };
    void N(IApplicationBuilder app, IServiceCollection services) {
        t.Abort();                              // thread-abort
        Console.WriteLine(d);                   // number-format
        app.UseMvc();                           // mvc-routing
        services.AddMvc();                      // mvc-json, mvc-json-numbers
        services.AddControllers(o => { });      // mvc-json-numbers
        services.SetCompatibilityVersion(1);    // compatibility-version
    }
}
class PriceController {
    public object Get(DateTime from,            // mvc-dates
        [FromQuery] DateTime? to) => null;      // mvc-dates
}
[ApiController] class Prices {
    public object Get(System.DateTime day) => day; // mvc-dates
}
"""
UNCHANGED = """using System.Text;
class B {
    double d; decimal m; string s; int i; Control control; int[] ids;
    object M() => new object[] {
        m.ToString("F2"), $"{m:0.00} {i}", "x" + i, d.ToString("G15"), d.ToString("R"), $"{d:G15}", (decimal)i, (int)m,
        (int)2.5, Math.Round(m, 2), Math.Round(d), Encoding.GetEncoding("utf-8"), Encoding.GetEncoding(65001),
        Encoding.UTF8, control.BeginInvoke(null), i.GetHashCode(), string.Compare(s, "a", StringComparison.Ordinal),
        s.IndexOf('a'), s.IndexOf("a", StringComparison.Ordinal), ids.Contains(1),
    };
    void N(IServiceCollection services) { services.AddControllers().AddNewtonsoftJson(); AddControllers(); }
    public object Get(DateTime day) => day;
}
class DayController {
    public object Post([FromBody] DateTime day) => day;
    public object Get(string day, DateTimeOffset at) => Next(DateTime.Parse(day));
    private object Next(DateTime day) => day;
}
"""


@pytest.fixture(scope="module")
def changes(sandbox):
    async def find() -> list[dict]:
        async with Toolbox(sandbox) as tools:
            files = {"Changed.cs": CHANGED, "Unchanged.cs": UNCHANGED}
            return (await tools.call("analysis", "find_breaking_changes", files=files))["found"]

    return asyncio.run(find())


def test_changed_behavior_is_found_in_the_right_line(changes):
    wanted = {
        (number, name)
        for number, line in enumerate(CHANGED.splitlines(), 1)
        if "// " in line and number > 1
        for name in line.split("// ")[1].strip().split(", ")
    }
    assert {(item["line"], item["id"]) for item in changes if item["file"] == "Changed.cs"} == wanted


async def test_projects_are_analyzed_separately(sandbox):
    files = {
        "A/Program.cs": "class Program { double x; string M() => x.ToString(); }",
        "B/Program.cs": "class Program { int x; string M() => x.ToString() + new Price().Net; }",
        "C/Price.cs": "public class Price { public double Net; }",
    }
    async with Toolbox(sandbox) as tools:
        groups = [
            {"files": ["A/Program.cs"], "context": []},
            {"files": ["B/Program.cs"], "context": ["C/Price.cs"]},
            {"files": ["C/Price.cs"], "context": []},
        ]
        found = (await tools.call("analysis", "find_breaking_changes", files=files, groups=groups))["found"]
    assert [(item["file"], item["id"]) for item in found] == [
        ("A/Program.cs", "number-format"),
        ("B/Program.cs", "number-format"),
    ]


def test_unchanged_code_is_not_reported(changes):
    assert [item for item in changes if item["file"] == "Unchanged.cs"] == []


async def test_changed_methods_are_found_without_formatting_and_comments(sandbox):
    before = """
namespace Shop;
public class Cart
{
    private static readonly int Limit = 5;
    public Cart(int size) { Size = size; }
    public int Size { get; }
    public int Twice => Size * 2;
    public int Same(int a) { return a; }
    public int Add(int a) => a + 1;
    public int Add(int? a, string[] b) => 1;
    public T Echo<T>(T a) => a;
    public void Gone() { }
    public class Line { public string Text(System.DateTime day) => "old"; }
}
"""
    after = before
    for old, new in {
        "= 5": "= 6",
        "Size = size": "Size = size + 1",
        "Size * 2": "Size + Size",
        "{ return a; }": "{\n // the same\n return a;\n }",
        "a + 1": "a + 10",
        "=> 1": "=> 2",
        "=> a;": "=> (a);",
        "public void Gone() { }": "public void New() { }",
        '"old"': '"new"',
    }.items():
        after = after.replace(old, new)
    async with Toolbox(sandbox) as tools:
        found = await tools.call("analysis", "changed_methods", before={"C.cs": before}, after={"C.cs": after})
    methods = {(item["type"], item["name"], *item["parameters"]): item for item in found["methods"]}
    assert set(methods) == {
        ("Shop.Cart", "Limit"),
        ("Shop.Cart", ".ctor", "Int32"),
        ("Shop.Cart", "get_Twice"),
        ("Shop.Cart", "Add", "Int32"),
        ("Shop.Cart", "Add", "Nullable`1", "String[]"),
        ("Shop.Cart", "Echo", "T"),
        ("Shop.Cart", "Gone"),
        ("Shop.Cart+Line", "Text", "DateTime"),
    }
    assert methods["Shop.Cart", "Add", "Int32"]["literals"] == ["n:1", "n:10"]
    assert methods["Shop.Cart+Line", "Text", "DateTime"]["literals"] == ["s:old", "s:new"]
    reasons = {key[1]: item["reason"] for key, item in methods.items() if item["reason"]}
    assert set(reasons) == {"Limit", "Echo", "Gone"} and "generic" in reasons["Echo"]


async def test_calls_of_own_extension_methods_become_static_calls(sandbox):
    before = """class A {
    object M() => new[] {
        list.MinBy(x => x.Size), // the smallest
        list
            .Where(x => x.Free) // only free ones
            .MinBy<Spot, int>(
                x => x.Size, other),
        a.Chunk().MinBy(x => x.Parts.Chunk()),
        list?.MinBy(x => 1),
        other.MinBy(x => 2),
    };
}
"""
    after = """class A {
    object M() => new[] {
        Own.MinBy(list, x => x.Size), // the smallest
        Own.MinBy<Spot, int>(list
            .Where(x => x.Free) // only free ones
            ,
                x => x.Size, other),
        Own.MinBy(Own.Chunk(a), x => Own.Chunk(x.Parts)),
        list?.MinBy(x => 1),
        other.MinBy(x => 2),
    };
}
"""
    calls = {f"A.cs:{line}:MinBy": "Own" for line in (3, 6, 8, 9)} | {"A.cs:8:Chunk": "Own", "B.cs:1:MinBy": "Own"}
    async with Toolbox(sandbox) as tools:
        files = {"A.cs": before, "B.cs": "class B { }"}
        result = await tools.call("analysis", "call_own_methods", files=files, calls=calls)
    assert result == {"files": {"A.cs": after}}

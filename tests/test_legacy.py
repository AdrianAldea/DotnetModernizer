"""Converting projects of .NET Framework. These tests need no .NET SDK."""

import re
from pathlib import Path

import pytest

from modernizer.upgrade import classic, legacy
from modernizer.upgrade.workspace import Workspace

SAMPLE = Path(__file__).parents[1] / "samples/net48-invoices"
XMLNS = 'xmlns="http://schemas.microsoft.com/developer/msbuild/2003"'


def old_project(body: str, properties: str = "") -> str:
    return f"""<?xml version="1.0" encoding="utf-8"?>
<Project ToolsVersion="15.0" DefaultTargets="Build" {XMLNS}>
  <PropertyGroup>
    <OutputType>Library</OutputType>
    <TargetFrameworkVersion>v4.7.2</TargetFrameworkVersion>
    {properties}
  </PropertyGroup>
  {body}
  <Import Project="$(MSBuildToolsPath)\\Microsoft.CSharp.targets" />
</Project>"""


def compiles(*names: str) -> str:
    return "<ItemGroup>" + "".join(f'<Compile Include="{name}" />' for name in names) + "</ItemGroup>"


def convert(files: dict[str, str], path: str = "src/App/App.csproj") -> classic.Converted:
    return classic.convert(path, files[path], sorted(files), files.__getitem__)


async def plan(files: dict[str, str], target: int = 10, available=None) -> legacy.Plan:
    async def lookup(name: str) -> list[str] | None:
        return available and available.get(name, [])

    texts = {path: text for path, text in files.items() if re.search(r"\.(csproj|vbproj|props|editorconfig)$", path)}
    return await legacy.plan(texts, sorted(files), files.__getitem__, target, lookup)


# --- One project file


def test_the_sample_becomes_a_short_project_file(tmp_path):
    workspace = Workspace.create(SAMPLE, tmp_path / "run")
    path = "src/Invoices.App/Invoices.App.csproj"
    project = classic.convert(path, workspace.read(path), workspace.paths(), workspace.read)
    assert project.write(["net48"], {}) == (
        '<Project Sdk="Microsoft.NET.Sdk">\n'
        "\n"
        "  <PropertyGroup>\n"
        "    <TargetFramework>net48</TargetFramework>\n"
        "    <OutputType>Exe</OutputType>\n"
        "    <AssemblyName>Invoices</AssemblyName>\n"
        "    <GenerateAssemblyInfo>false</GenerateAssemblyInfo>\n"
        "  </PropertyGroup>\n"
        "\n"
        "  <ItemGroup>\n"
        '    <Compile Include="..\\Shared\\Money.cs" Link="Shared\\Money.cs" />\n'
        '    <None Update="customers.csv" CopyToOutputDirectory="PreserveNewest" />\n'
        "  </ItemGroup>\n"
        "\n"
        "  <ItemGroup>\n"
        '    <ProjectReference Include="..\\Invoices.Core\\Invoices.Core.csproj" />\n'
        "  </ItemGroup>\n"
        "\n"
        "  <ItemGroup>\n"
        '    <Reference Include="System.Configuration" />\n'
        '    <Reference Include="Microsoft.CSharp" />\n'
        "  </ItemGroup>\n"
        "\n"
        "</Project>\n"
    )


def test_only_the_files_that_were_compiled_are_compiled():
    files = {
        "src/App/App.csproj": old_project(compiles("A.cs", "Models\\*.cs", "Gone.cs", "..\\Lost.cs")),
        "src/App/A.cs": "",
        "src/App/Models/B.cs": "",
        "src/App/Forgotten.cs": "",
        "src/App/Tools/Tools.csproj": "",
        "src/App/Tools/T.cs": "",
    }
    project = convert(files)
    text = project.write(["net10.0"], {})
    assert '<Compile Remove="Forgotten.cs" />' in text and '<Compile Remove="Tools\\**" />' in text
    assert "A.cs" not in text and "B.cs" not in text, "the SDK finds these files itself"
    assert project.sources == ["src/App/A.cs", "src/App/Models/B.cs"]
    assert "Lost.cs" not in text
    assert any("Gone.cs is listed in the project but does not exist" in note for note in project.notes)


def test_settings_that_change_the_program_are_kept():
    def group(name: str, inner: str) -> str:
        return (
            f"<PropertyGroup Condition=\" '$(Configuration)|$(Platform)' == '{name}|AnyCPU' \">{inner}</PropertyGroup>"
        )

    body = (
        group("Debug", "<DefineConstants>DEBUG;TRACE;DEMO</DefineConstants><AllowUnsafeBlocks>true</AllowUnsafeBlocks>")
        + group("Release", "<DefineConstants>TRACE</DefineConstants><AllowUnsafeBlocks>true</AllowUnsafeBlocks>"
                           "<NoWarn>1591</NoWarn><PlatformTarget>x86</PlatformTarget>")
        + "<PropertyGroup><CheckForOverflowUnderflow>true</CheckForOverflowUnderflow></PropertyGroup>"
    )  # fmt: skip
    files = {
        "src/App/App.csproj": old_project(body, "<AssemblyName>Other</AssemblyName><RootNamespace>App</RootNamespace>")
    }
    project = convert(files)
    assert dict(project.properties) == {
        "AssemblyName": "Other",
        "AllowUnsafeBlocks": "true",
        "CheckForOverflowUnderflow": "true",
    }
    assert project.conditional == [
        ("'$(Configuration)' == 'Debug'", [("DefineConstants", "$(DefineConstants);DEMO")]),
        ("'$(Configuration)' == 'Release'", [("NoWarn", "$(NoWarn);1591")]),
    ]
    assert project.notes == ["It was built for x86 only. Set PlatformTarget again if it loads native code."]


def test_assembly_attributes_are_not_written_twice():
    files = {
        "src/App/App.csproj": old_project(compiles("Properties\\AssemblyInfo.cs")),
        "src/App/Properties/AssemblyInfo.cs": '[assembly: AssemblyVersion("1.0.*")]',
    }
    text = convert(files).write(["net10.0"], {})
    assert "<GenerateAssemblyInfo>false<" in text and "<Deterministic>false<" in text


def test_packages_and_assemblies():
    body = (
        '<ItemGroup><Reference Include="Newtonsoft.Json, Version=12.0.0.0, Culture=neutral">'
        "<HintPath>..\\..\\packages\\Newtonsoft.Json.12.0.3\\lib\\net45\\Newtonsoft.Json.dll</HintPath></Reference>"
        '<Reference Include="Vendor"><HintPath>..\\..\\lib\\Vendor.dll</HintPath></Reference>'
        '<Reference Include="System.Net.Http"><HintPath>..\\packages\\Http.4.3\\a.dll</HintPath></Reference>'
        '<Reference Include="System.Core" /><COMReference Include="Excel" /></ItemGroup>'
    )
    files = {
        "src/App/App.csproj": old_project(body),
        "src/App/packages.config": '<?xml version="1.0"?>\n<packages><package id="Newtonsoft.Json" version="12.0.3" />'
        '<package id="StyleCop" version="1.0" developmentDependency="true" /></packages>',
        "lib/Vendor.dll": "",
    }
    project = convert(files)
    text = project.write(["net10.0"], {"System.Data.Odbc": "10.0.1"})
    assert '<PackageReference Include="Newtonsoft.Json" Version="12.0.3" />' in text
    assert '<PackageReference Include="StyleCop" Version="1.0" PrivateAssets="all" />' in text
    assert '<Reference Include="Vendor" HintPath="..\\..\\lib\\Vendor.dll" />' in text
    assert '<PackageReference Include="System.Data.Odbc" Version="10.0.1" />' in text
    assert "System.Core" not in text and "System.Net.Http" not in text
    assert any("COM library Excel" in note for note in project.notes)


def test_assemblies_of_the_framework_are_recognized_in_every_spelling():
    hint = "<HintPath>C:\\Windows\\Microsoft.NET\\assembly\\GAC_MSIL\\System.Transactions.dll</HintPath>"
    body = (
        '<ItemGroup><Reference Include="Microsoft.CSharp" /><Reference Include="System.XML" />'
        '<Reference Include="System.configuration" />'
        f'<Reference Include="System.Transactions, Version=4.0.0.0">{hint}</Reference></ItemGroup>'
    )
    project = convert({"src/App/App.csproj": old_project(body)})
    # `dynamic` needs the first one, and the SDK does not add it for .NET Framework.
    assert project.old_references == ["Microsoft.CSharp", "System.Configuration", "System.Transactions"]
    assert project.notes == []


def test_the_explanation_in_a_resource_file_is_not_an_image():
    text = "<root><!-- <data type='System.Drawing.Color'> application/x-microsoft.net.object --><data /></root>"
    body = '<ItemGroup><EmbeddedResource Include="Texts.resx" /></ItemGroup>'
    project = convert({"src/App/App.csproj": old_project(body), "src/App/Texts.resx": text})
    assert not project.has_images


def test_resources_keep_their_names():
    body = (
        '<ItemGroup><EmbeddedResource Include="Texts.resx" /><EmbeddedResource Include="Query.sql">'
        "<LogicalName>query</LogicalName></EmbeddedResource></ItemGroup>" + compiles("Texts.cs")
    )
    files = {
        "src/App/App.csproj": old_project(body),
        "src/App/Texts.resx": '<data type="System.Drawing.Bitmap, System.Drawing" />',
        "src/App/Texts.cs": "",
        "src/App/Query.sql": "",
    }
    project = convert(files)
    text = project.write(["net10.0"], {})
    assert '<EmbeddedResource Include="Query.sql" LogicalName="query" />' in text
    assert "<EmbeddedResourceUseDependentUponConvention>false<" in text
    assert "<GenerateResourceUsePreserializedResources>true<" in text and "System.Resources.Extensions" in text


def test_images_in_windows_forms_need_help_only_on_the_old_version():
    body = '<ItemGroup><Reference Include="System.Windows.Forms" /><EmbeddedResource Include="A.resx" /></ItemGroup>'
    files = {"src/App/App.csproj": old_project(body), "src/App/A.resx": '<data type="System.Drawing.Icon" />'}
    project = convert(files)
    assert "System.Resources.Extensions" in project.write(["net48"], {})
    assert "System.Resources.Extensions" not in project.write(["net10.0-windows"], {})


def test_build_steps_and_imports():
    body = (
        "<PropertyGroup><PostBuildEvent>copy $(TargetPath) c:\\deploy\ndel x &amp;&amp; exit</PostBuildEvent>"
        "</PropertyGroup>"
        '<Import Project="..\\..\\build\\Company.targets" /><Import Project="c:\\tools\\Other.targets" />'
        '<Import Project="..\\..\\packages\\X.1.0\\build\\X.targets" />'
        '<Target Name="BeforeBuild"><Message Text="Hello" /></Target>'
        '<Target Name="EnsureNuGetPackageBuildImports" BeforeTargets="PrepareForBuild" />'
    )
    files = {"src/App/App.csproj": old_project(body), "build/Company.targets": ""}
    project = convert(files)
    text = project.write(["net10.0"], {})
    assert '<Import Project="..\\..\\build\\Company.targets" />' in text
    assert "Other.targets" not in text and "X.targets" not in text and "EnsureNuGet" not in text
    assert '<Target Name="CustomBeforeBuild" BeforeTargets="BeforeBuild">' in text
    assert "c:\\deploy&#xD;&#xA;del x &amp;&amp; exit" in text and "== 'Windows_NT'" in text
    assert any("Other.targets was removed" in note for note in project.notes)


@pytest.mark.parametrize(("when", "is_noted"), [("OnBuildSuccess", False), ("Always", True), ("OnOutputUpdated", True)])
def test_a_lost_condition_of_a_build_event_is_noted(when, is_noted):
    event = f"<PostBuildEvent>x</PostBuildEvent><RunPostBuildEvent>{when}</RunPostBuildEvent>"
    body = f"<PropertyGroup>{event}</PropertyGroup>"
    project = convert({"src/App/App.csproj": old_project(body)})
    assert "RunPostBuildEvent" not in project.write(["net10.0"], {})
    assert any(f"the setting {when}" in note for note in project.notes) == is_noted


def test_desktop_projects():
    body = '<ItemGroup><Reference Include="System.Windows.Forms" /><Reference Include="WindowsBase" /></ItemGroup>'
    project = convert({"src/App/App.csproj": old_project(body, "<OutputType>WinExe</OutputType>")})
    assert project.is_windows
    assert ("UseWindowsForms", "true") in project.properties and (
        "EnableWindowsTargeting",
        "true",
    ) in project.properties


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (old_project(""), True),
        ('<Project Sdk="Microsoft.NET.Sdk"><TargetFramework>net48</TargetFramework></Project>', False),
        ('<Project>\n  <Sdk Name="Microsoft.NET.Sdk" />\n</Project>', False),
        ('<Project>\n  <Import Project="Sdk.props" Sdk="Microsoft.NET.Sdk" />\n</Project>', False),
        (f'<Project ToolsVersion="15.0" Sdk="Microsoft.NET.Sdk" {XMLNS}></Project>', False),
    ],
)
def test_the_old_format_is_recognized(text, expected):
    assert classic.is_classic(text) is expected


# --- The code


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("using System.Configuration;", ["System.Configuration.ConfigurationManager"]),
        ("using System.Data.SqlClient;", ["System.Data.SqlClient"]),
        ("// using System.Data.Odbc;\n/* EventLog */", []),
        ("using System.Drawing; Color c;", []),
        ("using System.Drawing;\nclass A { Bitmap b; }", ["System.Drawing.Common"]),
        ("using System.DirectoryServices.Protocols;", ["System.DirectoryServices.Protocols"]),
        ("using System.Configuration.Install;", []),
        ("[global::System.CodeDom.Compiler.GeneratedCodeAttribute()] class A;", []),
        ("var provider = new CSharpCodeProvider();", ["System.CodeDom"]),
    ],
)
def test_packages_that_replace_parts_of_the_framework(code, expected):
    assert classic.needed_packages(code, is_windows=False) == expected


def test_parts_that_do_not_exist_any_more_are_named_with_their_place():
    code = "// HttpContext.Current\nclass A {\n  object B() => HttpContext.Current;\n  ServiceHost c;\n}"
    assert classic.missing_technologies("A.cs", code) == [
        {"file": "A.cs", "text": "Line 3: System.Web does not exist in .NET."},
        {"file": "A.cs", "text": "Line 4: WCF services need the CoreWCF packages."},
    ]


# --- Whole solutions

WEB = (
    "<ProjectTypeGuids>{349C5851-65DF-11DA-9384-00065B846F21};{fae04ec0-301f-11d3-bf4b-00c04f79efbc}</ProjectTypeGuids>"
)


def reference(path: str) -> str:
    return f'<ItemGroup><ProjectReference Include="{path}"><Name>x</Name></ProjectReference></ItemGroup>'


async def test_libraries_of_a_web_application_support_both_versions():
    files = {
        "Web/Web.csproj": old_project(reference("..\\Data\\Data.csproj"), WEB),
        "Data/Data.csproj": old_project(
            reference("..\\Core\\Core.csproj") + compiles("Db.cs")
            + '<ItemGroup><Reference Include="System.Configuration" /></ItemGroup>'
        ),
        "Data/Db.cs": "using System.Configuration;",
        "Core/Core.csproj": old_project(""),
        "Tool/Tool.csproj": old_project(reference("..\\Core\\Core.csproj"), "<OutputType>Exe</OutputType>"),
    }  # fmt: skip
    result = await plan(files)
    assert "Web/Web.csproj" not in result.target
    assert "ASP.NET application (System.Web)" in result.manual[0]["text"]
    data = result.target["Data/Data.csproj"]
    assert "<TargetFrameworks>net472;net10.0</TargetFrameworks>" in data
    assert "<ItemGroup Condition=\"'$(TargetFramework)' == 'net472'\">\n    <Reference Include=\"System.Conf" in data
    assert (
        "<ItemGroup Condition=\"'$(TargetFramework)' != 'net472'\">\n    <PackageReference Include=\"System.Conf"
        in data
    )
    assert "<TargetFrameworks>net472;net10.0<" in result.target["Core/Core.csproj"]
    assert "<TargetFramework>net10.0<" in result.target["Tool/Tool.csproj"]
    assert "<TargetFramework>net472<" in result.baseline["Data/Data.csproj"]
    assert result.programs == ["Tool/Tool.csproj"]


async def test_projects_that_use_desktop_projects_are_for_windows_too():
    forms = '<ItemGroup><Reference Include="System.Windows.Forms" /></ItemGroup>'
    files = {
        "App/App.csproj": old_project(reference("../Controls/Controls.csproj"), "<OutputType>Exe</OutputType>"),
        "Controls/Controls.csproj": old_project(forms),
        "Core/Core.csproj": old_project(""),
    }
    result = await plan(files, target=9)
    assert "<TargetFramework>net9.0-windows<" in result.target["App/App.csproj"]
    assert "<TargetFramework>net9.0<" in result.target["Core/Core.csproj"]
    assert result.programs == [], "a program for Windows cannot be tried here"


async def test_test_projects_get_the_packages_that_run_them():
    body = '<ItemGroup><Reference Include="Microsoft.VisualStudio.QualityTools.UnitTestFramework" /></ItemGroup>'
    files = {
        "Old/Old.csproj": old_project(body),
        "New/New.csproj": old_project(""),
        "New/packages.config": '<packages><package id="xunit" version="2.4.1" />'
        '<package id="System.ValueTuple" version="4.5.0" /><package id="EntityFramework" version="6.1.3" /></packages>',
    }
    available = {"MSTest.TestFramework": ["2.0.0", "3.10.0", "3.11.1", "4.0.0"]}
    result = await plan(files, available=available)
    assert result.tests == ["Old/Old.csproj", "New/New.csproj"]
    old, new = result.target["Old/Old.csproj"], result.target["New/New.csproj"]
    assert '"MSTest.TestFramework" Version="3.11.1"' in old, "a new major version could need other code"
    assert '"MSTest.TestAdapter" Version="3.11.0"' in old and "Microsoft.NET.Test.Sdk" in old
    assert "xunit.runner.visualstudio" in new and '"EntityFramework" Version="6.5.1"' in new
    assert "ValueTuple" not in new and "ValueTuple" in result.baseline["New/New.csproj"]
    assert 'Version="6.1.3"' in result.baseline["New/New.csproj"]
    assert result.target["New/packages.config"] is None and result.baseline["New/packages.config"] is None


async def test_the_old_behavior_is_recorded_on_the_old_version():
    old = old_project("").replace("v4.7.2", "v4.0")
    tests = '<ItemGroup><Reference Include="Microsoft.VisualStudio.QualityTools.UnitTestFramework" /></ItemGroup>'
    result = await plan({"A/A.csproj": old, "T/T.csproj": old_project(tests).replace("v4.7.2", "v4.5")})
    assert "<TargetFramework>net40<" in result.baseline["A/A.csproj"]
    assert "<TargetFramework>net48<" in result.baseline["T/T.csproj"], "the test packages need 4.6.2"


async def test_analyzers_that_never_ran_do_not_stop_the_build():
    files = {
        "src/A/A.csproj": old_project(""),
        "B/B.csproj": old_project(""),
        "src/.editorconfig": "[*.cs]\ndotnet_diagnostic.CA3075.severity = error\n",
        ".editorconfig": "[*.cs]\ndotnet_diagnostic.CA3075.severity = warning\n",
    }
    result = await plan(files)
    assert "<EnableNETAnalyzers>false<" in result.target["src/A/A.csproj"]
    assert "EnableNETAnalyzers" not in result.target["B/B.csproj"]


async def test_sdk_style_projects_for_the_framework():
    files = {
        "App/App.csproj": '<Project Sdk="Microsoft.NET.Sdk">\n  <PropertyGroup>\n    <OutputType>Exe</OutputType>\n'
        "    <TargetFramework>net472</TargetFramework>\n  </PropertyGroup>\n  <ItemGroup>\n"
        '    <Reference Include="System.Configuration" />\n  </ItemGroup>\n</Project>\n',
        "App/A.cs": "using System.Configuration;",
        "Lib/Lib.csproj": '<Project Sdk="Microsoft.NET.Sdk">\n  <PropertyGroup>\n  </PropertyGroup>\n</Project>',
        "Directory.Build.props": "<Project><TargetFramework>net48</TargetFramework></Project>",
        "Both/Both.csproj": '<Project Sdk="X"><TargetFrameworks>net48;net6.0</TargetFrameworks></Project>',
    }
    result = await plan(files)
    assert result.projects == ["App/App.csproj", "Lib/Lib.csproj"]
    assert result.target["App/App.csproj"] == (
        '<Project Sdk="Microsoft.NET.Sdk">\n  <PropertyGroup>\n    <OutputType>Exe</OutputType>\n'
        "    <TargetFramework>net10.0</TargetFramework>\n  </PropertyGroup>\n\n  <ItemGroup>\n"
        '    <PackageReference Include="System.Configuration.ConfigurationManager" Version="10.0.0" />\n'
        "  </ItemGroup>\n\n</Project>\n"
    )
    assert "<TargetFramework>net10.0<" in result.target["Lib/Lib.csproj"]
    assert result.baseline == {}, "the old version is built from the original files"
    assert result.programs == ["App/App.csproj"]


async def test_versions_come_from_nuget_when_it_answers():
    files = {
        "A/A.csproj": old_project(compiles("A.cs")),
        "A/A.cs": "using System.Data.SqlClient; using System.Data.Odbc; using System.ServiceModel;",
    }
    offline = (await plan(files, target=9)).target["A/A.csproj"]
    assert '"System.Data.SqlClient" Version="4.9.0"' in offline and '"System.Data.Odbc" Version="9.0.0"' in offline
    assert '"System.ServiceModel.Http" Version="8.1.2"' in offline
    versions = {
        "System.Data.Odbc": ["8.0.0", "9.0.4", "10.0.1"],
        "System.ServiceModel.Http": ["6.2.0", "8.1.1", "10.1.0"],
    }
    online = (await plan(files, target=9, available=versions)).target["A/A.csproj"]
    assert '"System.Data.Odbc" Version="9.0.4"' in online and '"System.ServiceModel.Http" Version="8.1.1"' in online


async def test_one_project_file_per_folder_is_converted():
    silverlight = "<TargetFrameworkIdentifier>Silverlight</TargetFrameworkIdentifier>"
    files = {
        "Lib/Lib.Net35.csproj": old_project(reference("..\\Two\\Used.csproj")).replace("v4.7.2", "v3.5"),
        "Lib/Lib.Net45.csproj": old_project("").replace("v4.7.2", "v4.5"),
        "Lib/Lib.Net45.Signed.csproj": old_project("").replace("v4.7.2", "v4.5"),
        "Lib/Lib.Portable.csproj": old_project("", "<TargetFrameworkProfile>Profile7</TargetFrameworkProfile>"),
        "Lib/Lib.Silverlight.csproj": old_project("", silverlight),
        "Two/A.csproj": old_project(""),
        "Two/Used.csproj": old_project(""),
        "App/App.csproj": old_project(reference("..\\Two\\Used.csproj")),
    }
    result = await plan(files)
    assert result.projects == ["Lib/Lib.Net45.csproj", "Two/Used.csproj", "App/App.csproj"]
    assert "<TargetFramework>net10.0<" in result.target["Two/Used.csproj"], "a duplicate needs no old version"
    notes = {item["file"]: item["text"] for item in result.manual}
    assert "shares its folder with Lib.Net45.csproj" in notes["Lib/Lib.Net35.csproj"]
    assert "for Silverlight" in notes["Lib/Lib.Silverlight.csproj"]


async def test_projects_from_before_msbuild_stay():
    result = await plan({"A/A.csproj": "<VisualStudioProject><CSHARP /></VisualStudioProject>"})
    assert result.projects == [] and "older than Visual Studio 2005" in result.manual[0]["text"]


async def test_old_visual_basic_projects_stay():
    result = await plan({"A/A.vbproj": old_project("")})
    assert result.projects == [] and "Only C# project files are converted" in result.manual[0]["text"]

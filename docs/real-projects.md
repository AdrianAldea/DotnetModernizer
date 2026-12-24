# Test on real projects

## Modern projects

In December 2026 the upgrade ran on 73 projects from Microsoft's [dotnet/samples](https://github.com/dotnet/samples) repository, all to .NET 10 and **without a model**. The question was whether the mechanical part and the comparison work on code that nobody prepared for this tool.

| Result | Projects |
|---|---|
| Upgraded, same output | 46, with 5,879 output lines compared |
| Upgraded, compiles only | 17. Libraries, and programs that wait for input or never end |
| Could not be tested | 10. They need NuGet packages or files from outside their folder, which were not available |
| Wrong result, or a difference that was not real | 0 in the final version |

### How to read this

- These are small, clean samples. Most have fewer than ten files and none uses packages, because the test environment had no access to NuGet. Real business applications are harder.
- 51 of the 63 upgraded projects came from .NET 7, 4 from .NET 6, 5 from .NET 8 and 3 from .NET 9.
- No project needed a code change. So this says nothing about how well a model fixes problems.

### What it found in the tool

The first runs failed in ways that the tests had missed. Each one is fixed and has a test now.

| Problem | Fix |
|---|---|
| A library without programs crashed the comparison | "No results" is a valid result |
| Programs that print their own folder looked different, because the path contains `net8.0` | The version number of .NET itself is ignored |
| A program that prints without end used up all memory | Output is limited in the container and while unpacking |
| `./bin/Debug/net9.0` at the end of a path was reported as a difference | The version is ignored there too |
| A missing neighbor project gave a confusing compiler error | The tool names the reference and asks for the parent folder |

One sample with parallel loops printed its lines in another order in one of two upgrades. Two runs of the old version do not catch every random order. The report therefore says when only the order changed.

## .NET Framework projects

Two questions were tested separately, because the test environment could not download NuGet packages: Is the conversion of project files right? And does a real library work on .NET 10 afterwards?

### Converting old project files

The same repository contains 477 old-style C# projects, mostly samples for WCF and Workflow. All were planned as one large solution, which took two seconds. 450 were converted. The other 27 are web applications and old Workflow projects, which stay as they are.

The 442 converted projects without packages were then built for .NET Framework again, with the .NET 10 SDK and the reference assemblies of Mono. If that works, the conversion lost nothing that the compiler needs.

| Result | Projects |
|---|---|
| Builds after the conversion | 363 |
| Could not be judged. They need WPF (32), Workflow (28), or types and assemblies that are missing in Mono or in the test environment (19) | 79 |

### ServiceStack.Text 4.0.60

A JSON library from 2016 for .NET Framework 4.0, with 18 project files for different platforms. It was upgraded to .NET 10 with a small console program that prints 46 lines of its output.

| Step | Result |
|---|---|
| Rules | One main project was converted. The variants for Silverlight, Xamarin, Xbox and others were left out, with a reason |
| First build on .NET 10 | 3 errors. `AppDomain.DefineDynamicAssembly` does not exist any more |
| Fix in 2 lines, written by hand and applied like an answer of a model | Builds |
| Comparison | 9 of 46 lines differ. For example, the JSON contains `0.30000000000000004` where it was `0.3` |

The last point is why this tool compares. A web service with this library would silently send different numbers after the upgrade.

### What it found in the tool

| Problem | Fix |
|---|---|
| Projects refer to `Order.csproj`, but the file is `order.csproj`. Windows does not mind, Linux does | Names in project files are corrected |
| Code that uses `dynamic` did not compile, because the SDK does not reference `Microsoft.CSharp` for .NET Framework | The reference is kept |
| The explanation inside every `.resx` file was mistaken for an image | Comments are ignored |
| An `.editorconfig` turned analyzers into errors, which old projects never ran | Analyzers stay off for these projects, with a note |
| Libraries with one project file per platform in the same folder | One is converted, and the others are listed |
| Types with the same name in several projects hid findings of the scan | Every project is analyzed on its own |
| The scan of a large library took too long and stopped the upgrade | Files are analyzed once, and the upgrade continues without the scan if it fails |

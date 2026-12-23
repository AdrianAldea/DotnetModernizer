since: 1.0

# CSharpCodeProvider
CompileAssemblyFromSource and CompileAssemblyFromFile compile, but throw PlatformNotSupportedException in .NET. Use the package Microsoft.CodeAnalysis.CSharp: `CSharpCompilation.Create(...).Emit(stream)`, and load the result with AssemblyLoadContext.

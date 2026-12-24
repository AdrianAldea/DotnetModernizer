since: 1.0

# AppDomain.DefineDynamicAssembly and AssemblyBuilder.Save
In .NET, dynamic assemblies are created with `AssemblyBuilder.DefineDynamicAssembly(name, AssemblyBuilderAccess.Run)` instead of AppDomain.CurrentDomain.DefineDynamicAssembly. AssemblyBuilderAccess.RunAndSave and Save do not exist, so use Run. DefineDynamicModule takes only the name of the module. Saving to a file is possible from .NET 9 on with PersistedAssemblyBuilder.

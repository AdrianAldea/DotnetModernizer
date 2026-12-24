since: 1.0

# BeginInvoke and EndInvoke on delegates
These calls compile, but throw PlatformNotSupportedException in .NET, because they needed .NET Remoting. Use `Task.Run(() => action(argument))` and await it, or call `GetAwaiter().GetResult()` where EndInvoke was called. Control.BeginInvoke of Windows Forms and Dispatcher.BeginInvoke of WPF still work.

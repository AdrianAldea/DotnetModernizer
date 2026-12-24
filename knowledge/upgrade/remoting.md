since: 1.0

# NET Remoting and MarshalByRefObject
System.Runtime.Remoting does not exist in .NET. Use named pipes (System.IO.Pipes) or StreamJsonRpc between processes on one computer, and HTTP or gRPC between computers. Calls inside one process usually need no replacement: call the class directly.

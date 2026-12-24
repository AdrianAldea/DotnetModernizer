since: 1.0

# Process.Start with documents and web addresses
UseShellExecute is true by default in .NET Framework and false in .NET. Process.Start("report.pdf") or Process.Start("https://…") therefore fails with a Win32Exception. Use `Process.Start(new ProcessStartInfo(path) { UseShellExecute = true })`. Programs with a full path are not affected.

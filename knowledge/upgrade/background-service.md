since: 10

# BackgroundService.ExecuteAsync
Up to .NET 9, code before the first await ran during startup, and the next service waited for it. Since .NET 10 the whole method runs in the background. Move work that must finish before the app accepts requests to an override of StartAsync, before the call to base.StartAsync, or implement IHostedLifecycleService.

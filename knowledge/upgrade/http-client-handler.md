since: 9

# HttpClientFactory uses SocketsHttpHandler
The primary handler is a SocketsHttpHandler since .NET 9, so casting it to HttpClientHandler throws. Configure the handler with ConfigurePrimaryHttpMessageHandler and create the handler type that you need.

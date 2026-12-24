since: 9

# Forwarded headers from unknown proxies
The middleware ignores X-Forwarded headers from proxies that are not listed. Behind a load balancer the app may then see http and the wrong address. Add the proxy to KnownProxies or KnownNetworks. Since .NET 10, KnownNetworks is obsolete (ASPDEPR005): use KnownIPNetworks with System.Net.IPNetwork.

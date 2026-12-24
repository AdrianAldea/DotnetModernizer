since: 10

# Cookie authentication on API endpoints
Unauthenticated calls to known API endpoints return 401 or 403 since .NET 10 instead of a redirect to the login page. Clients that followed the redirect need a change. This is usually the better behavior.

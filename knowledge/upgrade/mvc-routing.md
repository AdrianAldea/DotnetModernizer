since: 3.0

# UseMvc and UseMvcWithDefaultRoute
Since ASP.NET Core 3.0, app.UseMvc() throws InvalidOperationException at startup, because endpoint routing is on by default. The smallest fix is `services.AddMvc(options => options.EnableEndpointRouting = false)`. The current way is `app.UseRouting(); app.UseAuthentication(); app.UseAuthorization(); app.UseEndpoints(endpoints => endpoints.MapControllers());`, with MapControllerRoute instead of MapRoute.

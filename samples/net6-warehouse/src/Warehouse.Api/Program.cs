using Warehouse;

var builder = WebApplication.CreateBuilder(args);
builder.Services.AddSingleton<Catalog>();
builder.Services.AddSingleton<ShippingCalculator>();

var app = builder.Build();

app.MapGet("/products", (Catalog catalog) => catalog.All);
app.MapGet("/products/{id:int}", (int id, Catalog catalog) =>
    catalog.Find(id) is { } product ? Results.Ok(product) : Results.NotFound());
app.MapGet("/products/{id:int}/shipping", (int id, Catalog catalog, ShippingCalculator shipping) =>
    catalog.Find(id) is { } product
        ? Results.Ok(new { method = shipping.Method(product), grams = shipping.BillableGrams(product) })
        : Results.NotFound());

app.Run();

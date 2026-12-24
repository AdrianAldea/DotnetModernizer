using System.Linq.Expressions;

namespace Warehouse;

public class Catalog
{
    private readonly List<Product> _products = new()
    {
        new() { Id = 1, Name = "Bolt", WeightInGrams = 4.5, Price = 0.10m },
        new() { Id = 2, Name = "Drill", WeightInGrams = 1800, Price = 89.90m },
        new() { Id = 3, Name = "Crane", WeightInGrams = 9_500_000_000, Price = 125_000m },
    };

    public IReadOnlyList<Product> All => _products;

    public Product? Find(int id) => _products.SingleOrDefault(product => product.Id == id);

    public IReadOnlyList<Product> FindMany(int[] ids) => Query(product => ids.Contains(product.Id));

    // Filters arrive as expressions, so that they can later be translated to SQL.
    private IReadOnlyList<Product> Query(Expression<Func<Product, bool>> filter) =>
        _products.Where(filter.Compile(preferInterpretation: true)).ToList();
}

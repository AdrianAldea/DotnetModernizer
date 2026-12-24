namespace Warehouse;

[Serializable]
public class Product
{
    public int Id { get; set; }
    public string Name { get; set; } = "";
    public double WeightInGrams { get; set; }
    public decimal Price { get; set; }
}

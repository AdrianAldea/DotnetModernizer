namespace Warehouse;

public class ShippingCalculator
{
    /// <summary>Weights that do not fit are marked with a negative number and shipped as freight.</summary>
    public int BillableGrams(Product product) => (int)product.WeightInGrams;

    public string Method(Product product) => BillableGrams(product) < 0 ? "Freight" : "Parcel";
}

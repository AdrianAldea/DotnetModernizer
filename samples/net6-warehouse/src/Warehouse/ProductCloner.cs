using System.Runtime.Serialization.Formatters.Binary;

namespace Warehouse;

public class ProductCloner
{
    public Product Clone(Product product)
    {
        using var stream = new MemoryStream();
        var formatter = new BinaryFormatter();
#pragma warning disable SYSLIB0011
        formatter.Serialize(stream, product);
        stream.Position = 0;
        return (Product)formatter.Deserialize(stream);
#pragma warning restore SYSLIB0011
    }
}

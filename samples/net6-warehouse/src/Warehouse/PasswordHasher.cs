using System.Security.Cryptography;

namespace Warehouse;

public class PasswordHasher
{
    public string Hash(string password, byte[] salt)
    {
        using var derive = new Rfc2898DeriveBytes(password, salt, 10_000);
        return Convert.ToBase64String(derive.GetBytes(32));
    }
}

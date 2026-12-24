since: 7

# Rfc2898DeriveBytes constructors (SYSLIB0041, SYSLIB0060)
The constructors without a hash algorithm always used SHA1. Replace them with the static method: `Rfc2898DeriveBytes.Pbkdf2(password, salt, iterations, HashAlgorithmName.SHA1, outputLength)`. Keep SHA1 and the same number of iterations, because any other value produces different hashes and locks out every existing user. A stronger algorithm needs a planned migration of the stored hashes. The static method exists since .NET 6.

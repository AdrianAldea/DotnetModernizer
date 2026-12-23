since: 6

# Obsolete cryptography types (SYSLIB0021, SYSLIB0022, SYSLIB0023)
Replace SHA256Managed and SHA256CryptoServiceProvider with SHA256.Create() or SHA256.HashData. Replace RNGCryptoServiceProvider with RandomNumberGenerator.Create() or RandomNumberGenerator.GetBytes. Replace RijndaelManaged with Aes.Create(), and set the same mode, padding, key size and block size. Aes supports only a block size of 128.

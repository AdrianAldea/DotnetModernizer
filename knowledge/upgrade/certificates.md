since: 9

# X509Certificate2 constructors (SYSLIB0057)
Loading a certificate from bytes or a file through a constructor is obsolete. Use X509CertificateLoader.LoadCertificate for a public certificate and X509CertificateLoader.LoadPkcs12 or LoadPkcs12FromFile for a file with a private key. The new methods do not guess the format.

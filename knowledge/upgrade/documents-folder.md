since: 8

# SpecialFolder.Personal and MyDocuments on Linux and macOS
Up to .NET 7 these returned the home folder. Since .NET 8 they return the Documents folder, or an empty string if it does not exist, which turns an absolute path into a relative one. Use `Environment.SpecialFolder.UserProfile` to keep the home folder.

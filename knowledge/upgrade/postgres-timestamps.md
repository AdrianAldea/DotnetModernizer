since: 6

# Npgsql 6: timestamps
DateTime values with Kind Utc are stored as timestamp with time zone, and other kinds are rejected for that type. Use DateTime.UtcNow, or set the switch Npgsql.EnableLegacyTimestampBehavior until the data is converted.

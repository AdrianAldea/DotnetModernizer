# Case sensitivity and collation
Many SQL Server databases use a case-insensitive collation, so WHERE Tier = 'gold' also matches GOLD. PostgreSQL compares text case-sensitively. Check the source collation, then use a nondeterministic ICU collation, citext, or lower() with a matching index.

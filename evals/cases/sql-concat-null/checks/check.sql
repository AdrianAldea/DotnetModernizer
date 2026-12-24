DO $$
BEGIN
    -- all parts present
    ASSERT (SELECT full_name('Ana', 'M', 'Pop')) IS NOT DISTINCT FROM ('Ana M Pop'),
        format('SELECT full_name(''Ana'', ''M'', ''Pop''): expected ''Ana M Pop'', got %s', coalesce((SELECT full_name('Ana', 'M', 'Pop'))::text, 'NULL'));
    -- + with NULL returns NULL in SQL Server
    ASSERT (SELECT full_name('Ana', NULL, 'Pop')) IS NOT DISTINCT FROM (NULL::text),
        format('SELECT full_name(''Ana'', NULL, ''Pop''): expected NULL::text, got %s', coalesce((SELECT full_name('Ana', NULL, 'Pop'))::text, 'NULL'));
END $$;

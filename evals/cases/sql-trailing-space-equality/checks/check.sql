DO $$
BEGIN
    -- equal
    ASSERT (SELECT codes_match('A1', 'A1')) IS NOT DISTINCT FROM (true),
        format('SELECT codes_match(''A1'', ''A1''): expected true, got %s', coalesce((SELECT codes_match('A1', 'A1'))::text, 'NULL'));
    -- SQL Server ignores trailing spaces when it compares
    ASSERT (SELECT codes_match('A1', 'A1  ')) IS NOT DISTINCT FROM (true),
        format('SELECT codes_match(''A1'', ''A1  ''): expected true, got %s', coalesce((SELECT codes_match('A1', 'A1  '))::text, 'NULL'));
    -- leading spaces count
    ASSERT (SELECT codes_match('A1', ' A1')) IS NOT DISTINCT FROM (false),
        format('SELECT codes_match(''A1'', '' A1''): expected false, got %s', coalesce((SELECT codes_match('A1', ' A1'))::text, 'NULL'));
    -- NULL is not a match
    ASSERT (SELECT codes_match('A1', NULL)) IS NOT DISTINCT FROM (false),
        format('SELECT codes_match(''A1'', NULL): expected false, got %s', coalesce((SELECT codes_match('A1', NULL))::text, 'NULL'));
END $$;

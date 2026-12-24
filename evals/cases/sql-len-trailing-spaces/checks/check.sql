DO $$
BEGIN
    -- no spaces
    ASSERT (SELECT code_length('abc')) IS NOT DISTINCT FROM (3),
        format('SELECT code_length(''abc''): expected 3, got %s', coalesce((SELECT code_length('abc'))::text, 'NULL'));
    -- LEN ignores trailing spaces
    ASSERT (SELECT code_length('abc  ')) IS NOT DISTINCT FROM (3),
        format('SELECT code_length(''abc  ''): expected 3, got %s', coalesce((SELECT code_length('abc  '))::text, 'NULL'));
    -- LEN counts leading spaces
    ASSERT (SELECT code_length('  abc')) IS NOT DISTINCT FROM (5),
        format('SELECT code_length(''  abc''): expected 5, got %s', coalesce((SELECT code_length('  abc'))::text, 'NULL'));
END $$;

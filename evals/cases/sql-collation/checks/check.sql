INSERT INTO users VALUES (1, 'Adrian');
DO $$
BEGIN
    -- exact match
    ASSERT (SELECT find_user('Adrian')) IS NOT DISTINCT FROM (1),
        format('SELECT find_user(''Adrian''): expected 1, got %s', coalesce((SELECT find_user('Adrian'))::text, 'NULL'));
    -- the source collation ignores case
    ASSERT (SELECT find_user('ADRIAN')) IS NOT DISTINCT FROM (1),
        format('SELECT find_user(''ADRIAN''): expected 1, got %s', coalesce((SELECT find_user('ADRIAN'))::text, 'NULL'));
    -- unknown user
    ASSERT (SELECT find_user('Ana')) IS NOT DISTINCT FROM (NULL::integer),
        format('SELECT find_user(''Ana''): expected NULL::integer, got %s', coalesce((SELECT find_user('Ana'))::text, 'NULL'));
END $$;

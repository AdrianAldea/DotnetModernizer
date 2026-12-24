DO $$
BEGIN
    -- value present
    ASSERT (SELECT region_code('RO')) IS NOT DISTINCT FROM ('RO'),
        format('SELECT region_code(''RO''): expected ''RO'', got %s', coalesce((SELECT region_code('RO'))::text, 'NULL'));
    -- ISNULL converts the default to VARCHAR(3)
    ASSERT (SELECT region_code(NULL)) IS NOT DISTINCT FROM ('UNK'),
        format('SELECT region_code(NULL): expected ''UNK'', got %s', coalesce((SELECT region_code(NULL))::text, 'NULL'));
END $$;

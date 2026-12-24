DO $$
BEGIN
    -- DATEDIFF counts crossed midnights
    ASSERT (SELECT days_open('2026-01-01 23:59', '2026-01-02 00:01')) IS NOT DISTINCT FROM (1),
        format('SELECT days_open(''2026-01-01 23:59'', ''2026-01-02 00:01''): expected 1, got %s', coalesce((SELECT days_open('2026-01-01 23:59', '2026-01-02 00:01'))::text, 'NULL'));
    -- same day
    ASSERT (SELECT days_open('2026-01-01 00:01', '2026-01-01 23:59')) IS NOT DISTINCT FROM (0),
        format('SELECT days_open(''2026-01-01 00:01'', ''2026-01-01 23:59''): expected 0, got %s', coalesce((SELECT days_open('2026-01-01 00:01', '2026-01-01 23:59'))::text, 'NULL'));
    -- whole days
    ASSERT (SELECT days_open('2026-01-01', '2026-01-31')) IS NOT DISTINCT FROM (30),
        format('SELECT days_open(''2026-01-01'', ''2026-01-31''): expected 30, got %s', coalesce((SELECT days_open('2026-01-01', '2026-01-31'))::text, 'NULL'));
END $$;

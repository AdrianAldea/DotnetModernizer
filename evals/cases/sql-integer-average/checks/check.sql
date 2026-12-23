INSERT INTO reviews VALUES (1, 4), (1, 5), (2, 3);
DO $$
BEGIN
    -- AVG over INT returns a truncated INT
    ASSERT (SELECT average_rating(1)) IS NOT DISTINCT FROM (4::numeric),
        format('SELECT average_rating(1): expected 4::numeric, got %s', coalesce((SELECT average_rating(1))::text, 'NULL'));
    -- single review
    ASSERT (SELECT average_rating(2)) IS NOT DISTINCT FROM (3::numeric),
        format('SELECT average_rating(2): expected 3::numeric, got %s', coalesce((SELECT average_rating(2))::text, 'NULL'));
    -- no reviews
    ASSERT (SELECT average_rating(9)) IS NOT DISTINCT FROM (NULL::numeric),
        format('SELECT average_rating(9): expected NULL::numeric, got %s', coalesce((SELECT average_rating(9))::text, 'NULL'));
END $$;

DO $$
BEGIN
    -- 0.509 is truncated
    ASSERT (SELECT commission(10.18)) IS NOT DISTINCT FROM (0.50),
        format('SELECT commission(10.18): expected 0.50, got %s', coalesce((SELECT commission(10.18))::text, 'NULL'));
    -- exact value
    ASSERT (SELECT commission(100)) IS NOT DISTINCT FROM (5.00),
        format('SELECT commission(100): expected 5.00, got %s', coalesce((SELECT commission(100))::text, 'NULL'));
    -- truncation goes toward zero
    ASSERT (SELECT commission(-10.18)) IS NOT DISTINCT FROM (-0.50),
        format('SELECT commission(-10.18): expected -0.50, got %s', coalesce((SELECT commission(-10.18))::text, 'NULL'));
END $$;

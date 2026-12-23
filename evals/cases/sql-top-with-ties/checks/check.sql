INSERT INTO sellers VALUES (1, 100), (2, 80), (3, 80), (4, 10);
DO $$
BEGIN
    -- sellers 2 and 3 are tied
    ASSERT (SELECT array_agg(t.seller_id ORDER BY t.seller_id) FROM top_sellers() t) IS NOT DISTINCT FROM (ARRAY[1, 2, 3]),
        format('SELECT array_agg(t.seller_id ORDER BY t.seller_id) FROM top_sellers() t: expected ARRAY[1, 2, 3], got %s', coalesce((SELECT array_agg(t.seller_id ORDER BY t.seller_id) FROM top_sellers() t)::text, 'NULL'));
END $$;

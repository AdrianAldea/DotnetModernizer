INSERT INTO invoices VALUES (1, 1, 10, false), (2, 1, 20, true), (3, 1, 30, false), (4, 2, 40, false);
DO $$
BEGIN
    -- only open invoices of customer 1
    ASSERT (SELECT array_agg(g.invoice_id) FROM get_open_invoices(1) g) IS NOT DISTINCT FROM (ARRAY[1, 3]),
        format('SELECT array_agg(g.invoice_id) FROM get_open_invoices(1) g: expected ARRAY[1, 3], got %s', coalesce((SELECT array_agg(g.invoice_id) FROM get_open_invoices(1) g)::text, 'NULL'));
END $$;

INSERT INTO customers (name) VALUES ('Ana'), ('Dan');
INSERT INTO orders (customer_id, total, created_at) VALUES
    (1, NULL, now()), (1, 10, now()), (1, 30, now()), (1, 20, now()),
    (1, 999, now() - interval '40 days'), (2, 500, now()), (2, NULL, now());
DO $$
DECLARE actual numeric[];
BEGIN
    SELECT array_agg(t.total) INTO actual FROM get_top_orders(1) t;
    ASSERT actual = ARRAY[30, 20, 10]::numeric[],
        format('get_top_orders(1) expected {30,20,10}, got %s', actual);
    SELECT array_agg(t.total) INTO actual FROM get_top_orders(1, 60) t;
    ASSERT actual = ARRAY[999, 30, 20]::numeric[], format('get_top_orders(1, 60) expected {999,30,20}, got %s', actual);
    SELECT array_agg(t.total) INTO actual FROM get_top_orders(2) t;
    ASSERT actual = ARRAY[500, 0]::numeric[], format('get_top_orders(2) expected {500,0}, got %s', actual);
END $$;

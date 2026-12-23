INSERT INTO customers (name) VALUES ('Ana');
INSERT INTO orders (customer_id) VALUES (1);
DO $$
BEGIN
    ASSERT (SELECT needs_approval FROM orders WHERE order_id = 1) = false, 'needs_approval must default to false';
    ASSERT (SELECT created_at FROM orders WHERE order_id = 1) IS NOT NULL, 'created_at must have a default';
    BEGIN
        INSERT INTO orders (customer_id) VALUES (999);
        RAISE EXCEPTION 'foreign key on customer_id is missing';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
END $$;

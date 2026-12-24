INSERT INTO accounts (email) VALUES ('a@example.com'), (NULL);
DO $$
BEGIN
    BEGIN
        INSERT INTO accounts (email) VALUES (NULL);
        RAISE EXCEPTION 'inserting a second NULL email: expected unique_violation, got no error';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;
END $$;

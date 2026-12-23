INSERT INTO employees (full_name, site, hourly_rate) VALUES ('Ana', 'NORTH', 20.1234);
INSERT INTO payslips (employee_id, gross_pay) VALUES (1, 100);
DO $$
BEGIN
    ASSERT (SELECT hourly_rate FROM employees) = 20.1234, 'hourly_rate must keep four decimals';
    ASSERT (SELECT is_paid FROM payslips) = false, 'is_paid must default to false';
    ASSERT (SELECT created_at FROM payslips) IS NOT NULL, 'created_at must have a default';
    BEGIN
        INSERT INTO time_entries (employee_id, work_date, minutes) VALUES (1, '2026-03-02', -1);
        RAISE EXCEPTION 'negative minutes must be rejected';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO time_entries (employee_id, work_date, minutes) VALUES (999, '2026-03-02', 60);
        RAISE EXCEPTION 'foreign key on employee_id is missing';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
END $$;

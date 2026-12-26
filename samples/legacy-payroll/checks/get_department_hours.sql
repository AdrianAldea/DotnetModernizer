-- The expected rows follow documented SQL Server behavior. They were not recorded on a real SQL Server.
INSERT INTO departments (name) VALUES ('Warehouse'), ('Finance');
INSERT INTO employees (department_id, full_name, site, hourly_rate) VALUES
    (1, 'Ana', 'NORTH', 20), (2, 'Dan', 'OFFICE', 25), (NULL, 'Eva', 'OFFICE', 30);
INSERT INTO time_entries (employee_id, work_date, minutes) VALUES
    (1, '2026-03-02', 100), (1, '2026-03-31', 105), (2, '2026-03-01', 119), (3, '2026-03-15', 60),
    (1, '2026-02-28', 480), (2, '2026-04-01', 480), (3, '2025-03-15', 480);
DO $$
DECLARE actual text;
BEGIN
    SELECT string_agg(concat_ws('|', coalesce(t.department, '(none)'), t.entries, t.average_minutes, t.hours), ', ')
    INTO actual FROM get_department_hours(2026, 3) AS t(department, entries, average_minutes, hours);
    ASSERT actual = '(none)|1|60|1, Finance|1|119|1, Warehouse|2|102|3',
        format('get_department_hours(2026, 3) expected (none)|1|60|1, Finance|1|119|1, Warehouse|2|102|3, got %s', actual);
    SELECT count(*)::text INTO actual FROM get_department_hours(2024, 1);
    ASSERT actual = '0', format('a month without entries must return no rows, got %s', actual);
END $$;

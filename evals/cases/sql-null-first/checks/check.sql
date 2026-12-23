INSERT INTO tasks VALUES (1, '2026-01-02'), (2, NULL), (3, '2026-01-01');
DO $$
BEGIN
    -- SQL Server sorts NULL first in ascending order
    ASSERT (SELECT array_agg(l.task_id) FROM list_tasks() l) IS NOT DISTINCT FROM (ARRAY[2, 3, 1]),
        format('SELECT array_agg(l.task_id) FROM list_tasks() l: expected ARRAY[2, 3, 1], got %s', coalesce((SELECT array_agg(l.task_id) FROM list_tasks() l)::text, 'NULL'));
END $$;

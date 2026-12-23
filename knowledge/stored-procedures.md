# Stored procedures that return rows
A SQL Server procedure that ends in SELECT becomes a PostgreSQL function with RETURNS TABLE. Output columns become PL/pgSQL variables, so an unqualified column with the same name is ambiguous; qualify columns with a table alias. TOP n becomes LIMIT n, ISNULL becomes COALESCE, DATEADD becomes interval arithmetic with make_interval.

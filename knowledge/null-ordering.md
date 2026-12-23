# NULL ordering
SQL Server treats NULL as the lowest value: first in ASC, last in DESC. PostgreSQL treats NULL as the highest value: last in ASC, first in DESC. Add NULLS LAST to DESC and NULLS FIRST to ASC on nullable columns to keep the legacy order.

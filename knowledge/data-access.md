# SqlClient and DataSet to ADO.NET with PostgreSQL
Replace SqlConnection, SqlDataAdapter and DataSet with an injected DbDataSource and async readers. The host registers NpgsqlDataSource. Never build SQL by concatenation; use parameters. Replace SCOPE_IDENTITY() with INSERT ... RETURNING. BIT maps to boolean, so do not send 0 or 1.

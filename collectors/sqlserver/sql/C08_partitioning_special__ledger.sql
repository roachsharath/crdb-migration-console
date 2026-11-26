-- C08 part "ledger": SQL Server 2022 / Azure SQL ledger tables. Fails (blanked) before 2022.
SET NOCOUNT ON;
SELECT
  (SELECT COUNT(*) FROM sys.tables WHERE ledger_type <> 0) AS ledger_tables,
  (SELECT (SELECT object = s.name + '.' + t.name, t.ledger_type_desc
           FROM sys.tables t JOIN sys.schemas s ON s.schema_id = t.schema_id WHERE t.ledger_type <> 0 FOR JSON PATH)) AS ledger_table_list
FOR JSON PATH, WITHOUT_ARRAY_WRAPPER;

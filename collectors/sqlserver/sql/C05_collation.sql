-- C05_collation: server/db/column collations, case sensitivity, identifier hygiene.
SET NOCOUNT ON;
WITH cols AS (
  SELECT s.name + '.' + t.name AS object, c.name AS column_name, c.collation_name
  FROM sys.columns c JOIN sys.tables t ON t.object_id = c.object_id JOIN sys.schemas s ON s.schema_id = t.schema_id
  WHERE t.is_ms_shipped = 0 AND c.collation_name IS NOT NULL
),
dbcoll AS (SELECT collation_name FROM sys.databases WHERE database_id = DB_ID()),
idents AS (
  SELECT kind = 'table', name = s.name + '.' + t.name FROM sys.tables t JOIN sys.schemas s ON s.schema_id = t.schema_id WHERE t.is_ms_shipped = 0
  UNION ALL SELECT 'column', c.name FROM sys.columns c JOIN sys.tables t ON t.object_id = c.object_id WHERE t.is_ms_shipped = 0
  UNION ALL SELECT 'index', i.name FROM sys.indexes i JOIN sys.tables t ON t.object_id = i.object_id WHERE t.is_ms_shipped = 0 AND i.name IS NOT NULL
  UNION ALL SELECT 'routine', o.name FROM sys.objects o WHERE o.type IN ('P','FN','IF','TF','TR','V') AND o.is_ms_shipped = 0
)
SELECT
  CAST(SERVERPROPERTY('Collation') AS nvarchar(128))            AS server_collation,
  (SELECT collation_name FROM dbcoll)                           AS database_collation,
  CASE WHEN (SELECT collation_name FROM dbcoll) LIKE '%\_CS\_%' ESCAPE '\' THEN 1 ELSE 0 END AS database_case_sensitive,
  (SELECT collation_name, cnt = COUNT(*), tables = COUNT(DISTINCT object)
   FROM cols GROUP BY collation_name ORDER BY cnt DESC FOR JSON PATH) AS column_collations,
  (SELECT COUNT(*) FROM cols WHERE collation_name LIKE '%\_CI\_%' ESCAPE '\') AS case_insensitive_columns,
  (SELECT COUNT(*) FROM cols WHERE collation_name LIKE '%\_CS\_%' ESCAPE '\') AS case_sensitive_columns,
  (SELECT COUNT(*) FROM cols WHERE collation_name LIKE '%\_BIN%' ESCAPE '\')  AS binary_collation_columns,
  (SELECT COUNT(*) FROM cols WHERE collation_name LIKE '%\_AI%' ESCAPE '\' OR collation_name LIKE '%\_AI\_%' ESCAPE '\') AS accent_insensitive_columns,
  (SELECT object, column_name, collation_name FROM cols
   WHERE collation_name <> (SELECT collation_name FROM dbcoll) ORDER BY object FOR JSON PATH) AS columns_differing_from_db_default,
  (SELECT COUNT(*) FROM idents WHERE name LIKE '%[^A-Za-z0-9_]%')             AS identifiers_needing_quotes,
  (SELECT COUNT(*) FROM idents WHERE name COLLATE Latin1_General_CS_AS <> LOWER(name) COLLATE Latin1_General_CS_AS) AS mixed_case_identifiers,
  (SELECT COUNT(*) FROM idents WHERE LEN(name) > 63)                          AS identifiers_over_63,
  (SELECT TOP 200 kind, name FROM idents WHERE name LIKE '%[^A-Za-z0-9_]%' OR LEN(name) > 63 ORDER BY kind, name FOR JSON PATH) AS problem_identifiers
FOR JSON PATH, WITHOUT_ARRAY_WRAPPER;

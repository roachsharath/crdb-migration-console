WITH colcoll AS (
  SELECT table_schema || '.' || table_name || '.' || column_name AS object, crdb_sql_type AS data_type, collation_name AS collation
  FROM information_schema.columns
  WHERE table_catalog = current_database() AND collation_name IS NOT NULL AND collation_name <> 'default'
    AND table_schema NOT IN ('crdb_internal','pg_catalog','information_schema','pg_extension')
),
quoted_rel AS (
  SELECT schema_name || '.' || name AS object FROM crdb_internal.tables
  WHERE database_name = current_database() AND state = 'PUBLIC' AND schema_name NOT IN ('crdb_internal','pg_catalog','information_schema','pg_extension')
    AND (name <> lower(name) OR name !~ '^[a-z_][a-z0-9_]*$')
),
quoted_col AS (
  SELECT table_schema || '.' || table_name || '.' || column_name AS object FROM information_schema.columns
  WHERE table_catalog = current_database() AND table_schema NOT IN ('crdb_internal','pg_catalog','information_schema','pg_extension')
    AND is_hidden = 'NO' AND (column_name <> lower(column_name) OR column_name !~ '^[a-z_][a-z0-9_]*$')
)
SELECT json_build_object(
  'encoding', 'UTF8',
  'note', 'CockroachDB has no database-level collation; only explicit COLLATE columns matter',
  'columns_with_explicit_collation', (SELECT coalesce(json_agg(c), '[]') FROM colcoll c),
  'columns_with_explicit_collation_count', (SELECT count(*) FROM colcoll),
  'identifiers_requiring_quotes', json_build_object(
      'relations_count', (SELECT count(*) FROM quoted_rel),
      'relations', (SELECT coalesce(json_agg(object), '[]') FROM (SELECT object FROM quoted_rel LIMIT 300) q),
      'columns_count', (SELECT count(*) FROM quoted_col),
      'columns', (SELECT coalesce(json_agg(object), '[]') FROM (SELECT object FROM quoted_col LIMIT 300) q)),
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'low' AS severity, 'MIXED_CASE_IDENTIFIERS' AS code,
             'Identifiers that need double quotes; carried as-is by BACKUP/RESTORE but must be quoted in any hand-written IMPORT or MOLT config' AS message,
             (SELECT count(*) FROM quoted_rel) + (SELECT count(*) FROM quoted_col) AS count, (SELECT json_agg(object) FROM (SELECT object FROM quoted_rel LIMIT 100) o) AS objects
      WHERE (SELECT count(*) FROM quoted_rel) + (SELECT count(*) FROM quoted_col) > 0
  ) f)
);

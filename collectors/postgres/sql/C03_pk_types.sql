WITH pk AS (
  SELECT n.nspname || '.' || c.relname AS object, a.attname AS column_name, k.ord AS position,
         cardinality(con.conkey) AS pk_columns,
         format_type(a.atttypid, a.atttypmod) AS data_type,
         a.attidentity, pg_get_expr(d.adbin, d.adrelid) AS default_expr,
         GREATEST(c.reltuples,0)::bigint AS est_rows
  FROM pg_constraint con
  JOIN pg_class c ON c.oid = con.conrelid JOIN pg_namespace n ON n.oid = c.relnamespace
  CROSS JOIN LATERAL unnest(con.conkey) WITH ORDINALITY AS k(attnum, ord)
  JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = k.attnum
  LEFT JOIN pg_attrdef d ON d.adrelid = c.oid AND d.adnum = a.attnum
  WHERE con.contype = 'p' AND NOT c.relispartition
    AND n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg\_%'
),
classified AS (
  SELECT object, column_name, position, pk_columns, data_type, est_rows,
         CASE WHEN attidentity IN ('a','d') THEN 'identity'
              WHEN default_expr LIKE 'nextval(%' THEN 'sequence'
              WHEN data_type LIKE 'timestamp%' OR data_type = 'date' THEN 'temporal'
              WHEN data_type = 'uuid' THEN 'uuid'
              WHEN data_type IN ('integer','bigint','smallint') THEN 'integer_app_assigned'
              WHEN data_type LIKE 'character varying%' OR data_type = 'text' THEN 'string'
              ELSE 'other' END AS key_kind,
         coalesce(default_expr, '') AS default_expr
  FROM pk
),
lead_cols AS (
  SELECT object, column_name, data_type, key_kind, est_rows, pk_columns,
         key_kind IN ('identity','sequence','temporal') AS hotspot_risk,
         data_type = 'integer' AS is_int4
  FROM classified WHERE position = 1
),
idx_lead AS (
  SELECT n.nspname || '.' || c.relname AS object, ic.relname AS index_name,
         a.attname AS leading_column, format_type(a.atttypid, a.atttypmod) AS data_type
  FROM pg_index i JOIN pg_class c ON c.oid = i.indrelid JOIN pg_class ic ON ic.oid = i.indexrelid
  JOIN pg_namespace n ON n.oid = c.relnamespace
  JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = i.indkey[0]
  WHERE NOT i.indisprimary AND i.indkey[0] > 0
    AND n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg\_%'
    AND (format_type(a.atttypid, a.atttypmod) LIKE 'timestamp%' OR format_type(a.atttypid, a.atttypmod) = 'date')
)
SELECT json_build_object(
  'tables_with_pk', (SELECT count(*) FROM lead_cols),
  'by_key_kind', (SELECT coalesce(json_agg(x ORDER BY n DESC), '[]') FROM (SELECT key_kind, count(*) AS n, sum(est_rows) AS est_rows FROM lead_cols GROUP BY 1) x),
  'composite_pk_tables', (SELECT count(*) FROM lead_cols WHERE pk_columns > 1),
  'pk_leading_columns', (SELECT coalesce(json_agg(l ORDER BY hotspot_risk DESC, est_rows DESC), '[]') FROM lead_cols l),
  'pk_all_columns', (SELECT coalesce(json_agg(c ORDER BY object, position), '[]') FROM classified c),
  'temporal_leading_indexes', (SELECT coalesce(json_agg(i), '[]') FROM idx_lead i),
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'high' AS severity, 'SEQUENTIAL_PK_HOTSPOT' AS code,
             'Primary keys led by a sequence, identity or timestamp column write to a single range in CockroachDB; use UUID, unique_rowid() or a hash-sharded primary key' AS message,
             count(*) AS count, json_agg(object) AS objects FROM lead_cols WHERE hotspot_risk HAVING count(*) > 0
      UNION ALL
      SELECT 'medium', 'TEMPORAL_LEADING_INDEX',
             'Secondary indexes led by a timestamp or date column concentrate writes; consider hash-sharded indexes',
             count(*), json_agg(object || ' (' || index_name || ')') FROM idx_lead HAVING count(*) > 0
      UNION ALL
      SELECT 'medium', 'INT4_PK',
             'Primary keys typed integer (INT4); CockroachDB defaults INT to INT8 and SERIAL to INT8, check application types',
             count(*), json_agg(object) FROM lead_cols WHERE is_int4 HAVING count(*) > 0
  ) f)
);

WITH seq AS (
  SELECT to_jsonb(s) AS j, c.oid AS seq_oid FROM pg_sequences s
  JOIN pg_namespace n ON n.nspname = s.schemaname JOIN pg_class c ON c.relnamespace = n.oid AND c.relname = s.sequencename AND c.relkind = 'S'
  WHERE s.schemaname NOT IN ('pg_catalog','information_schema') AND s.schemaname NOT LIKE 'pg\_%'
),
owned AS (
  SELECT d.objid AS seq_oid, n.nspname || '.' || c.relname || '.' || a.attname AS owned_by
  FROM pg_depend d JOIN pg_class c ON c.oid = d.refobjid JOIN pg_namespace n ON n.oid = c.relnamespace
  JOIN pg_attribute a ON a.attrelid = d.refobjid AND a.attnum = d.refobjsubid
  WHERE d.classid = 'pg_class'::regclass AND d.refclassid = 'pg_class'::regclass AND d.deptype IN ('a','i')
),
rows_ AS (
  SELECT (j->>'schemaname') || '.' || (j->>'sequencename') AS object, j->>'data_type' AS data_type,
         (j->>'start_value')::numeric AS start_value, (j->>'increment_by')::numeric AS increment_by,
         (j->>'min_value')::numeric AS min_value, (j->>'max_value')::numeric AS max_value,
         (j->>'cycle')::bool AS cycle, (j->>'cache_size')::bigint AS cache_size,
         (j->>'last_value')::numeric AS last_value, o.owned_by
  FROM seq LEFT JOIN owned o ON o.seq_oid = seq.seq_oid
),
ident AS (
  SELECT n.nspname || '.' || c.relname || '.' || a.attname AS object,
         CASE a.attidentity WHEN 'a' THEN 'always' WHEN 'd' THEN 'by default' END AS generated, format_type(a.atttypid, a.atttypmod) AS data_type
  FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE a.attidentity <> '' AND NOT a.attisdropped AND n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg\_%'
),
serial_cols AS (
  SELECT n.nspname || '.' || c.relname || '.' || a.attname AS object, format_type(a.atttypid, a.atttypmod) AS data_type, pg_get_expr(d.adbin, d.adrelid) AS default_expr
  FROM pg_attrdef d JOIN pg_attribute a ON a.attrelid = d.adrelid AND a.attnum = d.adnum
  JOIN pg_class c ON c.oid = d.adrelid JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE pg_get_expr(d.adbin, d.adrelid) LIKE 'nextval(%' AND n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg\_%'
)
SELECT json_build_object(
  'count', (SELECT count(*) FROM rows_),
  'last_value_visible', (SELECT bool_or(last_value IS NOT NULL) FROM rows_),
  'sequences', (SELECT coalesce(json_agg(r ORDER BY object), '[]') FROM rows_ r),
  'identity_columns', (SELECT coalesce(json_agg(i ORDER BY object), '[]') FROM ident i),
  'serial_default_columns', (SELECT coalesce(json_agg(s ORDER BY object), '[]') FROM serial_cols s),
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'info' AS severity, 'SEQUENCES_NOT_MIGRATED_BY_FETCH' AS code,
             'MOLT Fetch does not migrate sequences; each must be recreated and advanced with setval() during Finalize, or replaced with unique_rowid()/UUID' AS message,
             count(*) AS count, json_agg(object) AS objects FROM rows_ HAVING count(*) > 0
      UNION ALL
      SELECT 'medium', 'INT4_SEQUENCE_NEAR_LIMIT',
             'Integer sequences past 50% of the INT4 range; migrate as INT8 sequences',
             count(*), json_agg(object) FROM rows_ WHERE data_type = 'integer' AND last_value > 1073741823 HAVING count(*) > 0
      UNION ALL
      SELECT 'medium', 'SEQUENCE_CACHE_GT_1',
             'Sequences with CACHE > 1; CockroachDB supports per-node caching via CACHE but values are not gapless',
             count(*), json_agg(object) FROM rows_ WHERE cache_size > 1 HAVING count(*) > 0
  ) f)
);

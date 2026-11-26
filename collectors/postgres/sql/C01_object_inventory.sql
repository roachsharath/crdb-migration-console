WITH rel AS (
  SELECT c.oid, n.nspname, c.relname, c.relkind, c.reltuples, c.relpersistence,
         c.relispartition, c.relnatts, c.reltoastrelid
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg\_%'
),
tables AS (
  SELECT nspname || '.' || relname AS object, nspname AS schema, relname AS name,
         CASE relkind WHEN 'r' THEN 'table' WHEN 'p' THEN 'partitioned_table' WHEN 'f' THEN 'foreign_table' END AS kind,
         GREATEST(reltuples, 0)::bigint AS est_rows, relnatts AS n_columns,
         relpersistence = 'u' AS is_unlogged, relispartition AS is_partition,
         pg_total_relation_size(oid) AS total_bytes,
         pg_relation_size(oid) AS heap_bytes,
         pg_indexes_size(oid) AS index_bytes,
         CASE WHEN reltoastrelid <> 0 THEN pg_total_relation_size(reltoastrelid) ELSE 0 END AS toast_bytes
  FROM rel WHERE relkind IN ('r','p','f')
),
by_type AS (
  SELECT nspname AS schema,
         CASE relkind WHEN 'r' THEN 'table' WHEN 'p' THEN 'partitioned_table' WHEN 'v' THEN 'view'
                      WHEN 'm' THEN 'materialized_view' WHEN 'S' THEN 'sequence' WHEN 'f' THEN 'foreign_table'
                      WHEN 'i' THEN 'index' WHEN 'I' THEN 'partitioned_index' WHEN 'c' THEN 'composite_type' END AS kind,
         count(*) AS n
  FROM rel WHERE relkind IN ('r','p','v','m','S','f','i','I','c') GROUP BY 1,2
),
lob AS (
  SELECT n.nspname || '.' || c.relname || '.' || a.attname AS object,
         format_type(a.atttypid, a.atttypmod) AS data_type,
         CASE WHEN c.reltoastrelid <> 0 THEN pg_total_relation_size(c.reltoastrelid) ELSE 0 END AS table_toast_bytes
  FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace
  JOIN pg_type t ON t.oid = a.atttypid
  WHERE c.relkind IN ('r','p') AND a.attnum > 0 AND NOT a.attisdropped
    AND n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg\_%'
    AND t.typname IN ('bytea','text','json','jsonb','xml','lo')
),
lob_heavy AS (
  SELECT object, total_bytes, toast_bytes FROM tables
  WHERE toast_bytes > 1073741824 AND toast_bytes > total_bytes * 0.25
)
SELECT json_build_object(
  'database_bytes', pg_database_size(current_database()),
  'summary', (SELECT json_build_object(
      'tables', count(*) FILTER (WHERE kind = 'table' AND NOT is_partition),
      'partitioned_tables', count(*) FILTER (WHERE kind = 'partitioned_table'),
      'partitions', count(*) FILTER (WHERE is_partition),
      'foreign_tables', count(*) FILTER (WHERE kind = 'foreign_table'),
      'est_rows_total', sum(est_rows),
      'total_bytes', sum(total_bytes),
      'heap_bytes', sum(heap_bytes),
      'index_bytes', sum(index_bytes),
      'toast_bytes', sum(toast_bytes),
      'schemas', count(DISTINCT schema)) FROM tables),
  'objects_by_type', (SELECT coalesce(json_agg(b ORDER BY schema, kind), '[]') FROM by_type b),
  'schemas', (SELECT coalesce(json_agg(json_build_object('schema', s.nspname, 'owner', pg_get_userbyid(s.nspowner),
                 'relations', (SELECT count(*) FROM rel WHERE rel.nspname = s.nspname)) ORDER BY s.nspname), '[]')
              FROM pg_namespace s WHERE s.nspname NOT IN ('pg_catalog','information_schema') AND s.nspname NOT LIKE 'pg\_%'),
  'tables', (SELECT coalesce(json_agg(t ORDER BY total_bytes DESC), '[]') FROM tables t),
  'largest_tables', (SELECT coalesce(json_agg(t), '[]') FROM (SELECT object, est_rows, total_bytes FROM tables ORDER BY total_bytes DESC LIMIT 25) t),
  'lob_columns', (SELECT coalesce(json_agg(l ORDER BY table_toast_bytes DESC), '[]') FROM (SELECT * FROM lob LIMIT 500) l),
  'lob_column_count', (SELECT count(*) FROM lob),
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'medium' AS severity, 'LOB_HEAVY_TABLES' AS code,
             'Tables whose TOAST (large value) storage exceeds 1 GB and 25% of the table; values over 1 MB should move to object storage' AS message,
             count(*) AS count, json_agg(object) AS objects FROM lob_heavy HAVING count(*) > 0
  ) f)
);

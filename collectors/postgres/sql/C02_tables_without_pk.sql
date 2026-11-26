WITH t AS (
  SELECT c.oid, n.nspname || '.' || c.relname AS object, GREATEST(c.reltuples,0)::bigint AS est_rows,
         pg_total_relation_size(c.oid) AS total_bytes, c.relreplident
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE c.relkind IN ('r','p') AND NOT c.relispartition
    AND n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg\_%'
    AND NOT EXISTS (SELECT 1 FROM pg_constraint k WHERE k.conrelid = c.oid AND k.contype = 'p')
),
cand AS (
  SELECT t.oid, bool_or(i.indisunique AND NOT EXISTS (
            SELECT 1 FROM unnest(i.indkey) AS k(attnum) JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = k.attnum
            WHERE NOT a.attnotnull)) AS has_notnull_unique,
         count(*) FILTER (WHERE i.indisunique) AS unique_indexes
  FROM t LEFT JOIN pg_index i ON i.indrelid = t.oid GROUP BY t.oid
),
rows_ AS (
  SELECT t.object, t.est_rows, t.total_bytes,
         coalesce(c.has_notnull_unique, false) AS has_candidate_key, coalesce(c.unique_indexes,0) AS unique_indexes,
         CASE t.relreplident WHEN 'd' THEN 'default' WHEN 'n' THEN 'nothing' WHEN 'f' THEN 'full' WHEN 'i' THEN 'index' END AS replica_identity
  FROM t LEFT JOIN cand c ON c.oid = t.oid
)
SELECT json_build_object(
  'count', (SELECT count(*) FROM rows_),
  'with_candidate_key', (SELECT count(*) FROM rows_ WHERE has_candidate_key),
  'without_candidate_key', (SELECT count(*) FROM rows_ WHERE NOT has_candidate_key),
  'tables', (SELECT coalesce(json_agg(r ORDER BY total_bytes DESC), '[]') FROM rows_ r),
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'high' AS severity, 'NO_PK_TABLES' AS code,
             'Tables without a primary key: MOLT Fetch sharding and Replicator require a PK; CockroachDB will add a hidden rowid otherwise' AS message,
             count(*) AS count, json_agg(object) AS objects FROM rows_ HAVING count(*) > 0
      UNION ALL
      SELECT 'high', 'NO_PK_AND_NO_CANDIDATE_KEY',
             'Tables with no PK and no NOT NULL unique index: choose a natural key or add a surrogate before migration',
             count(*), json_agg(object) FROM rows_ WHERE NOT has_candidate_key HAVING count(*) > 0
  ) f)
);

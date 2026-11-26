WITH usr AS (SELECT oid FROM pg_namespace WHERE nspname NOT IN ('pg_catalog','information_schema') AND nspname NOT LIKE 'pg\_%'),
parted AS (
  SELECT n.nspname || '.' || c.relname AS object,
         CASE pt.partstrat WHEN 'r' THEN 'range' WHEN 'l' THEN 'list' WHEN 'h' THEN 'hash' END AS strategy,
         pg_get_partkeydef(c.oid) AS partition_key,
         (SELECT count(*) FROM pg_inherits i WHERE i.inhparent = c.oid) AS partitions,
         (SELECT bool_or(pc.relkind = 'p') FROM pg_inherits i JOIN pg_class pc ON pc.oid = i.inhrelid WHERE i.inhparent = c.oid) AS has_subpartitions,
         EXISTS (SELECT 1 FROM pg_inherits i JOIN pg_class pc ON pc.oid = i.inhrelid WHERE i.inhparent = c.oid AND pg_get_expr(pc.relpartbound, pc.oid) = 'DEFAULT') AS has_default_partition,
         (SELECT coalesce(sum(pg_total_relation_size(i.inhrelid)),0) FROM pg_inherits i WHERE i.inhparent = c.oid) AS total_bytes
  FROM pg_partitioned_table pt JOIN pg_class c ON c.oid = pt.partrelid JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE n.oid IN (SELECT oid FROM usr) AND NOT c.relispartition
),
inh AS (
  SELECT n.nspname || '.' || p.relname AS parent, count(*) AS children,
         json_agg(cn.nspname || '.' || ch.relname) AS child_tables
  FROM pg_inherits i JOIN pg_class p ON p.oid = i.inhparent JOIN pg_namespace n ON n.oid = p.relnamespace
  JOIN pg_class ch ON ch.oid = i.inhrelid JOIN pg_namespace cn ON cn.oid = ch.relnamespace
  WHERE p.relkind = 'r' AND n.oid IN (SELECT oid FROM usr) GROUP BY 1
),
mv AS (
  SELECT n.nspname || '.' || c.relname AS object, pg_total_relation_size(c.oid) AS total_bytes, c.relispopulated AS populated,
         length(pg_get_viewdef(c.oid)) AS definition_chars,
         (SELECT count(*) FROM pg_index i WHERE i.indrelid = c.oid) AS indexes
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind = 'm' AND n.oid IN (SELECT oid FROM usr)
),
vw AS (
  SELECT n.nspname || '.' || c.relname AS object, length(pg_get_viewdef(c.oid)) AS definition_chars,
         pg_get_viewdef(c.oid) ~* '\m(lateral|window|over\s*\(|recursive|tablesample|xmlagg|xpath|string_agg|array_agg|crosstab|dblink)\M' AS uses_advanced_features
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind = 'v' AND n.oid IN (SELECT oid FROM usr)
),
ft AS (
  SELECT n.nspname || '.' || c.relname AS object, s.srvname AS server, w.fdwname AS fdw
  FROM pg_foreign_table f JOIN pg_class c ON c.oid = f.ftrelid JOIN pg_namespace n ON n.oid = c.relnamespace
  JOIN pg_foreign_server s ON s.oid = f.ftserver JOIN pg_foreign_data_wrapper w ON w.oid = s.srvfdw
),
srv AS (SELECT s.srvname AS server, w.fdwname AS fdw FROM pg_foreign_server s JOIN pg_foreign_data_wrapper w ON w.oid = s.srvfdw),
unl AS (
  SELECT n.nspname || '.' || c.relname AS object, pg_total_relation_size(c.oid) AS total_bytes
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind IN ('r','p') AND c.relpersistence = 'u' AND n.oid IN (SELECT oid FROM usr)
),
tbs AS (
  SELECT t.spcname AS tablespace, count(*) AS relations
  FROM pg_class c JOIN pg_tablespace t ON t.oid = c.reltablespace JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE c.reltablespace <> 0 AND n.oid IN (SELECT oid FROM usr) GROUP BY 1
)
SELECT json_build_object(
  'partitioned_tables', (SELECT coalesce(json_agg(p ORDER BY total_bytes DESC), '[]') FROM parted p),
  'partitioned_table_count', (SELECT count(*) FROM parted),
  'partition_strategy_counts', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT strategy, count(*) AS tables, sum(partitions) AS partitions FROM parted GROUP BY 1) x),
  'inheritance', (SELECT coalesce(json_agg(i), '[]') FROM inh i),
  'materialized_views', (SELECT coalesce(json_agg(m ORDER BY total_bytes DESC), '[]') FROM mv m),
  'views_count', (SELECT count(*) FROM vw),
  'views', (SELECT coalesce(json_agg(v ORDER BY definition_chars DESC), '[]') FROM (SELECT * FROM vw ORDER BY definition_chars DESC LIMIT 500) v),
  'foreign_tables', (SELECT coalesce(json_agg(f), '[]') FROM ft f),
  'foreign_servers', (SELECT coalesce(json_agg(s), '[]') FROM srv s),
  'unlogged_tables', (SELECT coalesce(json_agg(u), '[]') FROM unl u),
  'tablespaces_in_use', (SELECT coalesce(json_agg(t), '[]') FROM tbs t),
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'high' AS severity, 'TABLE_INHERITANCE_UNSUPPORTED' AS code,
             'Table inheritance (non-partition) is not supported; flatten children into standalone tables or a single table with a discriminator' AS message,
             count(*) AS count, json_agg(parent) AS objects FROM inh HAVING count(*) > 0
      UNION ALL
      SELECT 'medium', 'PARTITIONED_TABLES',
             'Declaratively partitioned tables; CockroachDB partitioning is by PK prefix (Enterprise) and differs from PostgreSQL. MOLT Fetch loads the parent as one table',
             count(*), json_agg(object) FROM parted HAVING count(*) > 0
      UNION ALL
      SELECT 'medium', 'HASH_PARTITIONING',
             'Hash partitioning has no direct equivalent; usually replaced by no partitioning plus hash-sharded indexes',
             count(*), json_agg(object) FROM parted WHERE strategy = 'hash' HAVING count(*) > 0
      UNION ALL
      SELECT 'high', 'FOREIGN_TABLES_UNSUPPORTED',
             'Foreign data wrappers are not supported; replace with application-side federation, CDC, or copy the data',
             count(*), json_agg(object) FROM ft HAVING count(*) > 0
      UNION ALL
      SELECT 'low', 'MATERIALIZED_VIEWS',
             'Materialized views are supported but refresh is manual (REFRESH MATERIALIZED VIEW) and not concurrent',
             count(*), json_agg(object) FROM mv HAVING count(*) > 0
      UNION ALL
      SELECT 'info', 'UNLOGGED_TABLES',
             'UNLOGGED tables become regular replicated tables; if they were scratch tables consider excluding them',
             count(*), json_agg(object) FROM unl HAVING count(*) > 0
  ) f)
);

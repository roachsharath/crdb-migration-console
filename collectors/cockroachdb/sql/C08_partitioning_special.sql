WITH cs AS (
  SELECT descriptor_id, schema_name || '.' || descriptor_name AS object, descriptor_type, create_statement, has_partitions, is_multi_region
  FROM crdb_internal.create_statements
  WHERE database_name = current_database() AND NOT is_virtual AND NOT is_temporary AND schema_name NOT IN ('crdb_internal','pg_catalog','information_schema','pg_extension')
),
parts AS (
  SELECT t.schema_name || '.' || t.name AS object, count(*) AS partitions, count(*) FILTER (WHERE p.list_value IS NOT NULL) AS list_partitions, count(*) FILTER (WHERE p.range_value IS NOT NULL) AS range_partitions,
         count(DISTINCT p.index_id) AS partitioned_indexes
  FROM crdb_internal.partitions p JOIN crdb_internal.tables t ON t.table_id = p.table_id WHERE t.database_name = current_database() GROUP BY 1
),
db AS (SELECT primary_region, secondary_region, regions, survival_goal, placement_policy FROM crdb_internal.databases WHERE name = current_database()),
zones AS (
  SELECT coalesce(schema_name || '.' || table_name, database_name) || coalesce(' @' || index_name, '') || coalesce(' /' || partition_name, '') AS target, raw_config_sql
  FROM crdb_internal.zones WHERE database_name = current_database() AND raw_config_sql IS NOT NULL
),
ttl AS (
  SELECT object, substring(create_statement FROM 'ttl_expire_after = ''([^'']+)''') AS ttl_expire_after,
         substring(create_statement FROM 'ttl_expiration_expression = ''([^'']+)''') AS ttl_expiration_expression
  FROM cs WHERE descriptor_type = 'table' AND create_statement ~ 'ttl_expire_after|ttl_expiration_expression'
),
locality AS (SELECT object, substring(create_statement FROM 'LOCALITY (REGIONAL BY ROW[^\n]*|REGIONAL BY TABLE[^\n]*|GLOBAL)') AS locality FROM cs WHERE is_multi_region)
SELECT json_build_object(
  'partitioned_tables', (SELECT coalesce(json_agg(p ORDER BY partitions DESC), '[]') FROM parts p),
  'partitioned_table_count', (SELECT count(*) FROM parts),
  'multi_region', (SELECT json_build_object('primary_region', primary_region, 'secondary_region', secondary_region, 'regions', regions, 'survival_goal', survival_goal, 'placement_policy', placement_policy) FROM db),
  'is_multi_region_database', (SELECT primary_region IS NOT NULL FROM db),
  'table_localities', (SELECT coalesce(json_agg(l), '[]') FROM locality l),
  'locality_counts', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT split_part(locality, ' AS', 1) AS locality, count(*) AS n FROM locality GROUP BY 1) x),
  'zone_configs', (SELECT coalesce(json_agg(z), '[]') FROM zones z),
  'zone_config_count', (SELECT count(*) FROM zones),
  'ttl_tables', (SELECT coalesce(json_agg(t), '[]') FROM ttl t),
  'views_count', (SELECT count(*) FROM cs WHERE descriptor_type = 'view' AND create_statement NOT LIKE 'CREATE MATERIALIZED VIEW%'),
  'materialized_views', (SELECT coalesce(json_agg(object), '[]') FROM cs WHERE descriptor_type = 'view' AND create_statement LIKE 'CREATE MATERIALIZED VIEW%'),
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'medium' AS severity, 'CUSTOM_ZONE_CONFIGS' AS code,
             'Database, table, index or partition zone configurations; carried by BACKUP/RESTORE only with the right options, not by IMPORT, and constrained on Cloud Standard/Basic. Review each against the target topology' AS message,
             count(*) AS count, json_agg(target) AS objects FROM zones HAVING count(*) > 0
      UNION ALL
      SELECT 'medium', 'MULTI_REGION_DATABASE',
             'Multi-region database (regions, survival goal, table localities); target cluster must have matching regions before RESTORE, and Cloud Basic does not support multi-region',
             1, NULL::json FROM db WHERE primary_region IS NOT NULL
      UNION ALL
      SELECT 'medium', 'PARTITIONED_TABLES',
             'Explicit partitioning (Enterprise) with per-partition zone configs; verify the target license tier and region set',
             count(*), json_agg(object) FROM parts HAVING count(*) > 0
      UNION ALL
      SELECT 'info', 'ROW_LEVEL_TTL_TABLES',
             'Row-level TTL tables; TTL settings travel with BACKUP/RESTORE but must be re-declared after IMPORT. Pause TTL jobs during cutover',
             count(*), json_agg(object) FROM ttl HAVING count(*) > 0
      UNION ALL
      SELECT 'low', 'MATERIALIZED_VIEWS',
             'Materialized views must be refreshed on the target after data load',
             count(*), json_agg(object) FROM cs WHERE descriptor_type = 'view' AND create_statement LIKE 'CREATE MATERIALIZED VIEW%' HAVING count(*) > 0
  ) f)
);

WITH cs AS (
  SELECT descriptor_id, schema_name, descriptor_name, descriptor_type, create_statement, has_partitions, is_multi_region, is_virtual, is_temporary, state
  FROM crdb_internal.create_statements
  WHERE database_name = current_database() AND NOT is_virtual AND NOT is_temporary
    AND schema_name NOT IN ('crdb_internal','pg_catalog','information_schema','pg_extension')
),
rows_ AS (SELECT table_id, estimated_row_count FROM crdb_internal.table_row_statistics),
tables AS (
  SELECT cs.schema_name || '.' || cs.descriptor_name AS object, cs.schema_name AS schema, cs.descriptor_name AS name,
         CASE WHEN cs.descriptor_type = 'view' AND cs.create_statement LIKE 'CREATE MATERIALIZED VIEW%' THEN 'materialized_view'
              WHEN cs.descriptor_type = 'table' AND cs.create_statement ~ 'ttl_expire_after|ttl_expiration_expression' THEN 'table_with_ttl'
              ELSE cs.descriptor_type END AS kind,
         coalesce(r.estimated_row_count, 0) AS est_rows,
         (SELECT count(*) FROM crdb_internal.table_columns tc WHERE tc.descriptor_id = cs.descriptor_id AND NOT tc.hidden) AS n_columns,
         cs.has_partitions AS is_partitioned, cs.is_multi_region,
         (SELECT count(*) FROM crdb_internal.table_indexes ti WHERE ti.descriptor_id = cs.descriptor_id) AS indexes,
         cs.state
  FROM cs LEFT JOIN rows_ r ON r.table_id = cs.descriptor_id
  WHERE cs.descriptor_type = 'table'
),
by_type AS (
  SELECT schema_name AS schema,
         CASE WHEN descriptor_type = 'view' AND create_statement LIKE 'CREATE MATERIALIZED VIEW%' THEN 'materialized_view' ELSE descriptor_type END AS kind,
         count(*) AS n
  FROM cs GROUP BY 1,2
)
SELECT json_build_object(
  'summary', (SELECT json_build_object(
      'tables', count(*), 'tables_with_ttl', count(*) FILTER (WHERE kind = 'table_with_ttl'),
      'partitioned_tables', count(*) FILTER (WHERE is_partitioned), 'multi_region_tables', count(*) FILTER (WHERE is_multi_region),
      'est_rows_total', coalesce(sum(est_rows),0), 'indexes_total', coalesce(sum(indexes),0), 'schemas', count(DISTINCT schema)) FROM tables),
  'objects_by_type', (SELECT coalesce(json_agg(b ORDER BY schema, kind), '[]') FROM by_type b),
  'schemas', (SELECT coalesce(json_agg(json_build_object('schema', s.schema_name) ORDER BY s.schema_name), '[]')
              FROM information_schema.schemata s WHERE s.catalog_name = current_database() AND s.schema_name NOT IN ('crdb_internal','pg_catalog','information_schema','pg_extension')),
  'tables', (SELECT coalesce(json_agg(t ORDER BY est_rows DESC), '[]') FROM tables t),
  'largest_tables_by_rows', (SELECT coalesce(json_agg(t), '[]') FROM (SELECT object, est_rows, indexes FROM tables ORDER BY est_rows DESC LIMIT 25) t),
  'note', 'Byte sizes are in the sizes part (SHOW RANGES WITH DETAILS); row counts are optimizer estimates from table statistics'
);

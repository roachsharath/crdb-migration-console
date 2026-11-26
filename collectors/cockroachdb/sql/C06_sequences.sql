WITH s AS (
  SELECT cs.schema_name || '.' || cs.descriptor_name AS object, cs.create_statement,
         substring(cs.create_statement FROM 'CACHE (\d+)')::INT8 AS cache_size,
         cs.create_statement ~ 'PER NODE CACHE' AS per_node_cache,
         substring(cs.create_statement FROM 'INCREMENT (-?\d+)')::INT8 AS increment_by,
         cs.create_statement ~ 'VIRTUAL' AS is_virtual
  FROM crdb_internal.create_statements cs
  WHERE cs.database_name = current_database() AND cs.descriptor_type = 'sequence'
),
owned AS (
  SELECT table_schema || '.' || table_name || '.' || column_name AS owned_by, column_default
  FROM information_schema.columns
  WHERE table_catalog = current_database() AND column_default LIKE 'nextval(%'
),
ident AS (
  SELECT table_schema || '.' || table_name || '.' || column_name AS object, identity_generation AS generated, crdb_sql_type AS data_type
  FROM information_schema.columns WHERE table_catalog = current_database() AND is_identity = 'YES'
)
SELECT json_build_object(
  'count', (SELECT count(*) FROM s),
  'sequences', (SELECT coalesce(json_agg(json_build_object('object', object, 'cache_size', cache_size, 'per_node_cache', per_node_cache, 'increment_by', increment_by, 'is_virtual', is_virtual,
                  'owned_by', (SELECT string_agg(owned_by, ',') FROM owned o WHERE o.column_default LIKE '%' || split_part(s.object, '.', 2) || '%')) ORDER BY object), '[]') FROM s),
  'identity_columns', (SELECT coalesce(json_agg(i ORDER BY object), '[]') FROM ident i),
  'serial_default_columns', (SELECT coalesce(json_agg(json_build_object('object', owned_by, 'default_expr', column_default)), '[]') FROM owned),
  'note', 'Current values are not read (would need SELECT on each sequence); capture with SELECT last_value FROM <seq> just before cutover',
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'info' AS severity, 'SEQUENCES_PRESENT' AS code,
             'Sequences are carried by BACKUP/RESTORE and PCR, but not by EXPORT/IMPORT, and LDR does not replicate tables that own sequences. Plan setval() in Finalize for those paths' AS message,
             count(*) AS count, json_agg(object) AS objects FROM s HAVING count(*) > 0
  ) f)
);

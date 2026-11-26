WITH fk AS (
  SELECT rc.constraint_name, tc.table_schema || '.' || tc.table_name AS from_table, tc2.table_schema || '.' || tc2.table_name AS to_table,
         tc.table_schema <> tc2.table_schema AS cross_schema, rc.update_rule AS on_update, rc.delete_rule AS on_delete, rc.match_option AS match_type
  FROM information_schema.referential_constraints rc
  JOIN information_schema.table_constraints tc ON tc.constraint_name = rc.constraint_name AND tc.constraint_schema = rc.constraint_schema AND tc.constraint_type = 'FOREIGN KEY'
  JOIN information_schema.table_constraints tc2 ON tc2.constraint_name = rc.unique_constraint_name AND tc2.constraint_schema = rc.unique_constraint_schema
  WHERE rc.constraint_catalog = current_database()
),
chk AS (
  SELECT table_schema || '.' || table_name AS object, count(*) AS check_constraints FROM information_schema.table_constraints
  WHERE table_catalog = current_database() AND constraint_type = 'CHECK' AND constraint_name NOT LIKE '%_auto_not_null' AND table_schema NOT IN ('crdb_internal','pg_catalog','information_schema','pg_extension') GROUP BY 1
),
idx AS (
  SELECT t.schema_name || '.' || t.name AS object, i.index_name, i.index_type, i.is_unique, i.is_inverted, i.is_sharded, i.is_visible, i.shard_bucket_count,
         i.create_statement ~ ' WHERE ' AS is_partial, i.create_statement ~ ' STORING ' AS has_storing,
         i.create_statement ~* 'VECTOR INDEX|USING cspann' AS is_vector, i.create_statement ~ '\(\(|\w+\(' AS is_expression,
         i.create_statement, t.table_id, i.index_id
  FROM crdb_internal.table_indexes i JOIN crdb_internal.tables t ON t.table_id = i.descriptor_id
  WHERE t.database_name = current_database() AND t.state = 'PUBLIC' AND t.schema_name NOT IN ('crdb_internal','pg_catalog','information_schema','pg_extension')
),
usage AS (
  SELECT i.object, i.index_name, coalesce(u.total_reads, 0) AS total_reads, u.last_read
  FROM idx i LEFT JOIN crdb_internal.index_usage_statistics u ON u.table_id = i.table_id AND u.index_id = i.index_id WHERE i.index_type = 'secondary'
),
per_table AS (SELECT object, count(*) AS indexes FROM idx GROUP BY 1)
SELECT json_build_object(
  'foreign_keys', json_build_object(
      'count', (SELECT count(*) FROM fk), 'cross_schema', (SELECT count(*) FROM fk WHERE cross_schema),
      'by_on_delete', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT on_delete, count(*) AS n FROM fk GROUP BY 1) x),
      'list', (SELECT coalesce(json_agg(f ORDER BY from_table), '[]') FROM (SELECT * FROM fk ORDER BY from_table LIMIT 1000) f)),
  'check_constraints', json_build_object('total', (SELECT coalesce(sum(check_constraints),0) FROM chk), 'per_table', (SELECT coalesce(json_agg(c ORDER BY check_constraints DESC), '[]') FROM (SELECT * FROM chk ORDER BY check_constraints DESC LIMIT 300) c)),
  'indexes', json_build_object(
      'total', (SELECT count(*) FROM idx), 'secondary', (SELECT count(*) FROM idx WHERE index_type = 'secondary'),
      'unique', (SELECT count(*) FROM idx WHERE is_unique AND index_type = 'secondary'), 'inverted', (SELECT count(*) FROM idx WHERE is_inverted),
      'hash_sharded', (SELECT count(*) FROM idx WHERE is_sharded), 'partial', (SELECT count(*) FROM idx WHERE is_partial), 'storing', (SELECT count(*) FROM idx WHERE has_storing),
      'vector', (SELECT count(*) FROM idx WHERE is_vector), 'invisible', (SELECT count(*) FROM idx WHERE NOT is_visible),
      'special_indexes', (SELECT coalesce(json_agg(json_build_object('object', object, 'index_name', index_name, 'inverted', is_inverted, 'sharded', is_sharded, 'partial', is_partial, 'vector', is_vector, 'visible', is_visible, 'create_statement', create_statement)), '[]')
                          FROM (SELECT * FROM idx WHERE is_inverted OR is_sharded OR is_partial OR is_vector OR NOT is_visible LIMIT 300) s),
      'unused_secondary_indexes', (SELECT coalesce(json_agg(json_build_object('object', object, 'index_name', index_name, 'total_reads', total_reads)), '[]') FROM (SELECT * FROM usage WHERE total_reads = 0 LIMIT 300) u),
      'unused_secondary_index_count', (SELECT count(*) FROM usage WHERE total_reads = 0),
      'tables_with_many_indexes', (SELECT coalesce(json_agg(p ORDER BY indexes DESC), '[]') FROM (SELECT * FROM per_table WHERE indexes > 8 ORDER BY indexes DESC LIMIT 100) p)),
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'low' AS severity, 'UNUSED_SECONDARY_INDEXES' AS code,
             'Secondary indexes with zero reads since the last node restart; candidates to drop before migration to cut load and storage' AS message,
             count(*) AS count, json_agg(object || ' (' || index_name || ')') AS objects FROM usage WHERE total_reads = 0 HAVING count(*) > 0
      UNION ALL
      SELECT 'medium', 'VECTOR_INDEXES_REQUIRE_TARGET_VERSION',
             'Vector indexes require CockroachDB v25.2+ on the target',
             count(*), json_agg(object || ' (' || index_name || ')') FROM idx WHERE is_vector HAVING count(*) > 0
      UNION ALL
      SELECT 'info', 'FKS_AND_INDEXES_FOR_IMPORT_PATH',
             'If the EXPORT/IMPORT path is chosen, foreign keys and secondary indexes should be created after the load; BACKUP/RESTORE carries them intact',
             (SELECT count(*) FROM fk) + (SELECT count(*) FROM idx WHERE index_type = 'secondary'), NULL::json
      WHERE (SELECT count(*) FROM fk) + (SELECT count(*) FROM idx WHERE index_type = 'secondary') > 0
  ) f)
);

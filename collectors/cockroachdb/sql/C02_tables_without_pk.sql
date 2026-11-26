WITH t AS (
  SELECT t.table_id, t.schema_name || '.' || t.name AS object, coalesce(r.estimated_row_count,0) AS est_rows
  FROM crdb_internal.tables t LEFT JOIN crdb_internal.table_row_statistics r ON r.table_id = t.table_id
  WHERE t.database_name = current_database() AND t.state = 'PUBLIC' AND t.schema_name NOT IN ('crdb_internal','pg_catalog','information_schema','pg_extension')
    AND EXISTS (SELECT 1 FROM crdb_internal.table_columns c WHERE c.descriptor_id = t.table_id AND c.column_name = 'rowid' AND c.hidden AND c.default_expr = 'unique_rowid()')
    AND NOT EXISTS (SELECT 1 FROM crdb_internal.create_statements cs WHERE cs.descriptor_id = t.table_id AND cs.descriptor_type <> 'table')
),
cand AS (
  SELECT t.table_id, count(*) FILTER (WHERE i.is_unique AND i.index_type = 'secondary') AS unique_indexes FROM t LEFT JOIN crdb_internal.table_indexes i ON i.descriptor_id = t.table_id GROUP BY 1
)
SELECT json_build_object(
  'count', (SELECT count(*) FROM t),
  'note', 'CockroachDB tables always have a primary key; these use the implicit hidden rowid, which is invisible to applications and not stable across EXPORT/IMPORT or logical replication',
  'tables', (SELECT coalesce(json_agg(json_build_object('object', t.object, 'est_rows', t.est_rows, 'unique_indexes', c.unique_indexes) ORDER BY t.est_rows DESC), '[]') FROM t JOIN cand c ON c.table_id = t.table_id),
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'medium' AS severity, 'IMPLICIT_ROWID_PK' AS code,
             'Tables with the implicit hidden rowid primary key; fine for BACKUP/RESTORE and PCR, but EXPORT/IMPORT regenerates rowids and LDR requires an explicit key for conflict resolution' AS message,
             count(*) AS count, json_agg(object) AS objects FROM t HAVING count(*) > 0
  ) f)
);

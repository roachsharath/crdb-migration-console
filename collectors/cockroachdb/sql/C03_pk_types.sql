WITH pkcols AS (
  SELECT kcu.table_schema || '.' || kcu.table_name AS object, kcu.column_name, kcu.ordinal_position AS position,
         c.crdb_sql_type AS data_type, coalesce(c.column_default, '') AS default_expr, c.is_identity = 'YES' AS is_identity,
         (SELECT count(*) FROM information_schema.key_column_usage k2 WHERE k2.constraint_name = kcu.constraint_name AND k2.table_schema = kcu.table_schema AND k2.table_name = kcu.table_name) AS pk_columns
  FROM information_schema.table_constraints tc
  JOIN information_schema.key_column_usage kcu ON kcu.constraint_name = tc.constraint_name AND kcu.table_schema = tc.table_schema AND kcu.table_name = tc.table_name
  JOIN information_schema.columns c ON c.table_schema = kcu.table_schema AND c.table_name = kcu.table_name AND c.column_name = kcu.column_name
  WHERE tc.constraint_type = 'PRIMARY KEY' AND tc.table_catalog = current_database()
    AND tc.table_schema NOT IN ('crdb_internal','pg_catalog','information_schema','pg_extension')
),
sharded AS (
  SELECT t.schema_name || '.' || t.name AS object, bool_or(i.is_sharded) AS pk_sharded
  FROM crdb_internal.table_indexes i JOIN crdb_internal.tables t ON t.table_id = i.descriptor_id
  WHERE i.index_type = 'primary' AND t.database_name = current_database() GROUP BY 1
),
classified AS (
  SELECT p.*, coalesce(s.pk_sharded, false) AS pk_sharded,
    CASE WHEN column_name LIKE 'crdb_internal_%_shard_%' THEN 'shard_column'
         WHEN is_identity THEN 'identity'
         WHEN default_expr LIKE 'nextval(%' THEN 'sequence'
         WHEN default_expr LIKE 'unique_rowid()%' OR default_expr LIKE 'unordered_unique_rowid()%' THEN 'unique_rowid'
         WHEN data_type = 'UUID' THEN 'uuid'
         WHEN data_type LIKE 'TIMESTAMP%' OR data_type = 'DATE' THEN 'temporal'
         WHEN data_type IN ('INT8','INT4','INT2') THEN 'integer_app_assigned'
         WHEN data_type LIKE 'STRING%' OR data_type LIKE 'VARCHAR%' THEN 'string'
         ELSE 'other' END AS key_kind
  FROM pkcols p LEFT JOIN sharded s ON s.object = p.object
),
lead_cols AS (
  SELECT object, column_name, data_type, key_kind, pk_columns, pk_sharded,
         key_kind IN ('identity','sequence','temporal') AND NOT pk_sharded AS hotspot_risk
  FROM classified WHERE position = 1 OR (position = 2 AND EXISTS (SELECT 1 FROM classified c2 WHERE c2.object = classified.object AND c2.position = 1 AND c2.key_kind = 'shard_column'))
)
SELECT json_build_object(
  'tables_with_explicit_pk', (SELECT count(DISTINCT object) FROM lead_cols),
  'by_key_kind', (SELECT coalesce(json_agg(x ORDER BY n DESC), '[]') FROM (SELECT key_kind, count(*) AS n FROM lead_cols WHERE key_kind <> 'shard_column' GROUP BY 1) x),
  'hash_sharded_pks', (SELECT count(*) FROM sharded WHERE pk_sharded),
  'pk_leading_columns', (SELECT coalesce(json_agg(l ORDER BY hotspot_risk DESC, object), '[]') FROM lead_cols l WHERE key_kind <> 'shard_column'),
  'pk_all_columns', (SELECT coalesce(json_agg(json_build_object('object', object, 'column_name', column_name, 'position', position, 'data_type', data_type, 'key_kind', key_kind) ORDER BY object, position), '[]') FROM classified),
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'high' AS severity, 'SEQUENTIAL_PK_HOTSPOT' AS code,
             'Primary keys led by a sequence, identity or timestamp column without hash sharding; this is already a hotspot on the source cluster and will remain one on the target. Fix during migration if the schema is being recreated' AS message,
             count(*) AS count, json_agg(object) AS objects FROM lead_cols WHERE hotspot_risk HAVING count(*) > 0
      UNION ALL
      SELECT 'low', 'UNIQUE_ROWID_PKS',
             'unique_rowid() keys are time-ordered and mildly hot under very high insert rates; consider unordered_unique_rowid() or UUID on the new cluster',
             count(*), json_agg(object) FROM lead_cols WHERE key_kind = 'unique_rowid' HAVING count(*) > 0
  ) f)
);

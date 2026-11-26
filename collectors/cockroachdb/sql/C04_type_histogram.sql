WITH cols AS (
  SELECT c.table_schema || '.' || c.table_name || '.' || c.column_name AS object, c.crdb_sql_type AS data_type, c.data_type AS pg_type,
         c.is_generated = 'ALWAYS' AS is_generated, c.column_name
  FROM information_schema.columns c
  WHERE c.table_catalog = current_database() AND c.table_schema NOT IN ('crdb_internal','pg_catalog','information_schema','pg_extension')
    AND c.is_hidden = 'NO'
),
cls AS (
  SELECT object, data_type, is_generated,
    CASE WHEN pg_type = 'USER-DEFINED' THEN 'user_defined_type'
         WHEN data_type LIKE '%[]' THEN 'array'
         WHEN data_type LIKE 'VECTOR%' THEN 'vector'
         WHEN data_type IN ('TSVECTOR','TSQUERY') THEN 'fulltext'
         WHEN data_type IN ('GEOMETRY','GEOGRAPHY') OR data_type LIKE 'GEOMETRY(%' OR data_type LIKE 'GEOGRAPHY(%' THEN 'spatial'
         WHEN data_type = 'JSONB' THEN 'jsonb'
         WHEN data_type IN ('INT8','INT4','INT2') THEN lower(data_type)
         WHEN data_type LIKE 'DECIMAL%' THEN 'decimal'
         WHEN data_type IN ('FLOAT8','FLOAT4') THEN 'float'
         WHEN data_type LIKE 'STRING%' OR data_type LIKE 'VARCHAR%' OR data_type LIKE 'CHAR%' THEN 'string'
         WHEN data_type LIKE 'COLLATEDSTRING%' OR data_type LIKE '% COLLATE %' THEN 'collated_string'
         WHEN data_type = 'UUID' THEN 'uuid' WHEN data_type = 'BOOL' THEN 'bool' WHEN data_type = 'BYTES' THEN 'bytes'
         WHEN data_type LIKE 'TIMESTAMP%' THEN 'timestamp' WHEN data_type = 'DATE' THEN 'date' WHEN data_type LIKE 'TIME%' THEN 'time'
         WHEN data_type LIKE 'INTERVAL%' THEN 'interval' WHEN data_type LIKE 'BIT%' OR data_type LIKE 'VARBIT%' THEN 'bit'
         WHEN data_type = 'INET' THEN 'inet' WHEN data_type = 'OID' OR data_type LIKE 'REG%' THEN 'oid_type'
         WHEN data_type = 'PG_LSN' THEN 'pg_lsn' WHEN data_type = 'REFCURSOR' THEN 'refcursor' WHEN data_type = 'TUPLE' THEN 'tuple'
         ELSE 'other' END AS category
  FROM cols
),
hist AS (SELECT category, count(*) AS columns FROM cls GROUP BY 1)
SELECT json_build_object(
  'total_columns', (SELECT count(*) FROM cls),
  'generated_columns', (SELECT count(*) FROM cls WHERE is_generated),
  'histogram', (SELECT coalesce(json_agg(h ORDER BY columns DESC), '[]') FROM hist h),
  'raw_type_counts', (SELECT coalesce(json_agg(x ORDER BY columns DESC), '[]') FROM (SELECT data_type, count(*) AS columns FROM cls GROUP BY 1) x),
  'version_sensitive_columns', (SELECT coalesce(json_agg(json_build_object('object', object, 'data_type', data_type, 'category', category)), '[]') FROM cls WHERE category IN ('vector','fulltext','user_defined_type','collated_string','pg_lsn','refcursor','tuple')),
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'medium' AS severity, 'VECTOR_COLUMNS_REQUIRE_TARGET_VERSION' AS code,
             'VECTOR columns require CockroachDB v24.2+ (type) and v25.2+ (vector indexes) on the target' AS message,
             count(*) AS count, json_agg(object) AS objects FROM cls WHERE category = 'vector' HAVING count(*) > 0
      UNION ALL
      SELECT 'low', 'USER_DEFINED_TYPES_IN_USE',
             'Columns using ENUM or composite types; types must exist on the target before IMPORT and are carried by BACKUP/RESTORE but not by EXPORT CSV',
             count(*), json_agg(object) FROM cls WHERE category = 'user_defined_type' HAVING count(*) > 0
      UNION ALL
      SELECT 'low', 'COLLATED_STRINGS',
             'Collated string columns; verify the collation is available on the target version',
             count(*), json_agg(object) FROM cls WHERE category = 'collated_string' HAVING count(*) > 0
  ) f)
);

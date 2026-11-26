-- C03_pk_types: PK key columns, identity/sequential-GUID/temporal leading keys, clustered-not-PK.
SET NOCOUNT ON;
WITH pkcols AS (
  SELECT s.name + '.' + t.name AS object, k.name AS pk_name, i.type_desc AS pk_index_type,
         ic.key_ordinal AS position, c.name AS column_name,
         data_type = ty.name + CASE WHEN ty.name IN ('decimal','numeric') THEN '(' + CAST(c.precision AS varchar) + ',' + CAST(c.scale AS varchar) + ')'
                                    WHEN ty.name IN ('datetime2','time','datetimeoffset') THEN '(' + CAST(c.scale AS varchar) + ')'
                                    WHEN ty.name IN ('varchar','char','varbinary','binary') THEN '(' + CASE WHEN c.max_length = -1 THEN 'max' ELSE CAST(c.max_length AS varchar) END + ')'
                                    WHEN ty.name IN ('nvarchar','nchar') THEN '(' + CASE WHEN c.max_length = -1 THEN 'max' ELSE CAST(c.max_length/2 AS varchar) END + ')'
                                    ELSE '' END,
         base_type = ty.name, c.is_identity,
         idc.seed_value, idc.increment_value, idc.last_value,
         default_expr = dc.definition,
         pk_columns = (SELECT COUNT(*) FROM sys.index_columns x WHERE x.object_id = i.object_id AND x.index_id = i.index_id AND x.key_ordinal > 0),
         row_count = (SELECT SUM(p.row_count) FROM sys.dm_db_partition_stats p WHERE p.object_id = t.object_id AND p.index_id IN (0,1))
  FROM sys.key_constraints k
  JOIN sys.tables t ON t.object_id = k.parent_object_id JOIN sys.schemas s ON s.schema_id = t.schema_id
  JOIN sys.indexes i ON i.object_id = k.parent_object_id AND i.index_id = k.unique_index_id
  JOIN sys.index_columns ic ON ic.object_id = i.object_id AND ic.index_id = i.index_id AND ic.key_ordinal > 0
  JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id
  JOIN sys.types ty ON ty.user_type_id = c.user_type_id
  LEFT JOIN sys.identity_columns idc ON idc.object_id = c.object_id AND idc.column_id = c.column_id
  LEFT JOIN sys.default_constraints dc ON dc.parent_object_id = c.object_id AND dc.parent_column_id = c.column_id
  WHERE k.type = 'PK' AND t.is_ms_shipped = 0
),
classified AS (
  SELECT *,
         key_kind = CASE WHEN is_identity = 1 THEN 'identity'
                         WHEN base_type = 'uniqueidentifier' AND default_expr LIKE '%newsequentialid%' THEN 'sequential_guid'
                         WHEN base_type = 'uniqueidentifier' THEN 'uuid'
                         WHEN default_expr LIKE '%NEXT VALUE FOR%' THEN 'sequence'
                         WHEN base_type IN ('datetime','datetime2','smalldatetime','date','datetimeoffset') THEN 'temporal'
                         WHEN base_type IN ('int','bigint','smallint','tinyint','decimal','numeric') THEN 'integer_app_assigned'
                         WHEN base_type IN ('varchar','nvarchar','char','nchar') THEN 'string'
                         ELSE 'other' END
  FROM pkcols
),
leading AS (
  SELECT object, pk_name, pk_index_type, column_name, data_type, base_type, key_kind, pk_columns, row_count,
         seed_value, increment_value, last_value,
         hotspot_risk = CASE WHEN key_kind IN ('identity','sequence','sequential_guid','temporal') THEN 1 ELSE 0 END,
         is_int4_or_smaller = CASE WHEN base_type IN ('int','smallint','tinyint') THEN 1 ELSE 0 END
  FROM classified WHERE position = 1
),
clus_not_pk AS (
  SELECT s.name + '.' + t.name AS object, i.name AS clustered_index, i.is_unique,
         leading_column = (SELECT TOP 1 c.name FROM sys.index_columns ic JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id
                           WHERE ic.object_id = i.object_id AND ic.index_id = i.index_id AND ic.key_ordinal = 1)
  FROM sys.indexes i JOIN sys.tables t ON t.object_id = i.object_id JOIN sys.schemas s ON s.schema_id = t.schema_id
  WHERE i.index_id = 1 AND i.is_primary_key = 0 AND t.is_ms_shipped = 0
),
temporal_lead_idx AS (
  SELECT s.name + '.' + t.name AS object, i.name AS index_name, i.type_desc, c.name AS leading_column, ty.name AS data_type
  FROM sys.indexes i JOIN sys.tables t ON t.object_id = i.object_id JOIN sys.schemas s ON s.schema_id = t.schema_id
  JOIN sys.index_columns ic ON ic.object_id = i.object_id AND ic.index_id = i.index_id AND ic.key_ordinal = 1
  JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id
  JOIN sys.types ty ON ty.user_type_id = c.user_type_id
  WHERE i.is_primary_key = 0 AND i.index_id > 0 AND t.is_ms_shipped = 0
    AND (ty.name IN ('datetime','datetime2','smalldatetime','date','datetimeoffset') OR c.is_identity = 1)
)
SELECT
  (SELECT COUNT(*) FROM leading)                                        AS tables_with_pk,
  (SELECT key_kind, COUNT(*) AS cnt, SUM(row_count) AS rows_total FROM leading GROUP BY key_kind ORDER BY cnt DESC FOR JSON PATH) AS leading_key_kinds,
  (SELECT COUNT(*) FROM leading WHERE hotspot_risk = 1)                 AS hotspot_risk_tables,
  (SELECT COUNT(*) FROM leading WHERE is_int4_or_smaller = 1)           AS int4_or_smaller_pk_tables,
  (SELECT COUNT(*) FROM leading WHERE pk_columns > 1)                   AS composite_pk_tables,
  (SELECT MAX(pk_columns) FROM leading)                                 AS max_pk_width,
  (SELECT COUNT(*) FROM leading WHERE pk_index_type = 'NONCLUSTERED')   AS nonclustered_pk_tables,
  (SELECT object, pk_name, pk_index_type, column_name, data_type, key_kind, pk_columns, row_count,
          seed_value, increment_value, last_value, hotspot_risk, is_int4_or_smaller
   FROM leading ORDER BY hotspot_risk DESC, row_count DESC FOR JSON PATH) AS pk_leading_columns,
  (SELECT object, pk_name, position, column_name, data_type FROM classified WHERE pk_columns > 1 ORDER BY object, position FOR JSON PATH) AS composite_pk_columns,
  (SELECT * FROM clus_not_pk ORDER BY object FOR JSON PATH)             AS clustered_index_not_pk,
  (SELECT * FROM temporal_lead_idx ORDER BY object FOR JSON PATH)       AS secondary_indexes_with_sequential_leading_column
FOR JSON PATH, WITHOUT_ARRAY_WRAPPER;

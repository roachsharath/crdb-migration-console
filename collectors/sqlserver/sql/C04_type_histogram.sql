-- C04_type_histogram: column counts by type with CockroachDB-relevant flags (user tables only).
SET NOCOUNT ON;
WITH cols AS (
  SELECT s.name + '.' + t.name AS object, c.name AS column_name,
         ty.name AS type_name, bt.name AS base_type, ty.is_user_defined, ty.is_table_type,
         c.max_length, c.precision, c.scale, c.is_nullable, c.is_sparse, c.is_computed,
         c.is_rowguidcol, c.is_xml_document, c.xml_collection_id, c.collation_name
  FROM sys.columns c
  JOIN sys.tables t ON t.object_id = c.object_id JOIN sys.schemas s ON s.schema_id = t.schema_id
  JOIN sys.types ty ON ty.user_type_id = c.user_type_id
  JOIN sys.types bt ON bt.user_type_id = ty.system_type_id AND bt.is_user_defined = 0
  WHERE t.is_ms_shipped = 0
),
flagged AS (
  SELECT *,
    flag = CASE
      WHEN base_type IN ('image','text','ntext') THEN 'deprecated_lob'
      WHEN base_type = 'timestamp' THEN 'rowversion'
      WHEN base_type IN ('money','smallmoney') THEN 'money'
      WHEN base_type = 'tinyint' THEN 'tinyint_unsigned'
      WHEN base_type = 'datetime' THEN 'datetime_3ms'
      WHEN base_type = 'smalldatetime' THEN 'smalldatetime_minute'
      WHEN base_type = 'datetime2' AND scale > 6 THEN 'datetime2_precision_gt6'
      WHEN base_type = 'time' AND scale > 6 THEN 'time_precision_gt6'
      WHEN base_type = 'datetimeoffset' THEN 'datetimeoffset'
      WHEN base_type = 'uniqueidentifier' THEN 'uuid'
      WHEN base_type = 'xml' THEN CASE WHEN xml_collection_id <> 0 THEN 'xml_typed' ELSE 'xml_untyped' END
      WHEN base_type IN ('geography','geometry') THEN 'spatial'
      WHEN base_type = 'hierarchyid' THEN 'hierarchyid'
      WHEN base_type = 'sql_variant' THEN 'sql_variant'
      WHEN base_type IN ('varchar','nvarchar','varbinary') AND max_length = -1 THEN 'max_lob'
      WHEN base_type IN ('decimal','numeric') AND precision > 19 THEN 'decimal_wide'
      WHEN base_type IN ('float','real') THEN 'float'
      WHEN base_type = 'bit' THEN 'bit'
      ELSE 'plain' END
  FROM cols
)
SELECT
  (SELECT COUNT(*) FROM cols)                                               AS column_count,
  (SELECT base_type, cnt = COUNT(*), tables = COUNT(DISTINCT object),
          nullable = SUM(CAST(is_nullable AS int))
   FROM cols GROUP BY base_type ORDER BY cnt DESC FOR JSON PATH)           AS by_base_type,
  (SELECT flag, cnt = COUNT(*), tables = COUNT(DISTINCT object)
   FROM flagged WHERE flag <> 'plain' GROUP BY flag ORDER BY cnt DESC FOR JSON PATH) AS flags,
  (SELECT object, column_name, type_name, base_type, max_length, precision, scale, is_nullable, flag
   FROM flagged WHERE flag <> 'plain' ORDER BY flag, object FOR JSON PATH) AS flagged_columns,
  (SELECT base_type, scale, cnt = COUNT(*) FROM cols WHERE base_type IN ('datetime2','time','datetimeoffset')
   GROUP BY base_type, scale ORDER BY base_type, scale FOR JSON PATH)      AS temporal_precision_distribution,
  (SELECT precision, scale, cnt = COUNT(*) FROM cols WHERE base_type IN ('decimal','numeric')
   GROUP BY precision, scale ORDER BY cnt DESC FOR JSON PATH)             AS decimal_precision_distribution,
  (SELECT SUM(CASE WHEN base_type IN ('nchar','nvarchar') THEN 1 ELSE 0 END) FROM cols) AS unicode_string_columns,
  (SELECT SUM(CASE WHEN base_type IN ('char','varchar') THEN 1 ELSE 0 END) FROM cols)   AS ansi_string_columns,
  (SELECT COUNT(*) FROM cols WHERE is_sparse = 1)                           AS sparse_columns,
  (SELECT COUNT(*) FROM cols WHERE is_rowguidcol = 1)                       AS rowguidcol_columns,
  (SELECT COUNT(*) FROM cols WHERE is_user_defined = 1 AND is_table_type = 0) AS alias_type_columns,
  (SELECT name, base = TYPE_NAME(system_type_id), max_length, precision, scale, is_nullable, is_table_type
   FROM sys.types WHERE is_user_defined = 1 ORDER BY is_table_type, name FOR JSON PATH) AS user_defined_types
FOR JSON PATH, WITHOUT_ARRAY_WRAPPER;

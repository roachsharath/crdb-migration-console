-- C04_type_histogram__computed: computed columns (CRDB supports STORED/VIRTUAL but not all expressions).
SET NOCOUNT ON;
WITH cc AS (
  SELECT s.name + '.' + t.name AS object, cc.name AS column_name, cc.is_persisted,
         definition_length = LEN(cc.definition), definition = LEFT(cc.definition, 500),
         uses_function = CASE WHEN cc.definition LIKE '%(%' THEN 1 ELSE 0 END,
         is_indexed = CASE WHEN EXISTS (SELECT 1 FROM sys.index_columns ic WHERE ic.object_id = cc.object_id AND ic.column_id = cc.column_id) THEN 1 ELSE 0 END,
         uses_udf = CASE WHEN EXISTS (SELECT 1 FROM sys.sql_expression_dependencies d
                                     WHERE d.referencing_id = cc.object_id AND d.referencing_minor_id = cc.column_id
                                       AND d.referenced_class = 1) THEN 1 ELSE 0 END
  FROM sys.computed_columns cc
  JOIN sys.tables t ON t.object_id = cc.object_id JOIN sys.schemas s ON s.schema_id = t.schema_id
  WHERE t.is_ms_shipped = 0
)
SELECT
  (SELECT COUNT(*) FROM cc)                              AS computed_columns,
  (SELECT COUNT(*) FROM cc WHERE is_persisted = 1)       AS persisted,
  (SELECT COUNT(*) FROM cc WHERE is_persisted = 0)       AS virtual,
  (SELECT COUNT(*) FROM cc WHERE is_indexed = 1)         AS indexed,
  (SELECT COUNT(*) FROM cc WHERE uses_udf = 1)           AS referencing_udf,
  (SELECT * FROM cc ORDER BY object, column_name FOR JSON PATH) AS columns
FOR JSON PATH, WITHOUT_ARRAY_WRAPPER;

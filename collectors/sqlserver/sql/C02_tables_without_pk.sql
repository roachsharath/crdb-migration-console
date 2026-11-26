-- C02_tables_without_pk: heaps and tables lacking a PK; whether a unique index could stand in.
SET NOCOUNT ON;
WITH t AS (
  SELECT t.object_id, s.name + '.' + t.name AS object,
         has_pk = CASE WHEN EXISTS (SELECT 1 FROM sys.key_constraints k WHERE k.parent_object_id = t.object_id AND k.type = 'PK') THEN 1 ELSE 0 END,
         is_heap = CASE WHEN EXISTS (SELECT 1 FROM sys.indexes i WHERE i.object_id = t.object_id AND i.index_id = 0) THEN 1 ELSE 0 END,
         unique_index_count = (SELECT COUNT(*) FROM sys.indexes i WHERE i.object_id = t.object_id AND i.is_unique = 1 AND i.is_primary_key = 0),
         unique_notnull_index = (
           SELECT TOP 1 i.name FROM sys.indexes i
           WHERE i.object_id = t.object_id AND i.is_unique = 1 AND i.is_primary_key = 0 AND i.has_filter = 0
             AND NOT EXISTS (SELECT 1 FROM sys.index_columns ic JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id
                             WHERE ic.object_id = i.object_id AND ic.index_id = i.index_id AND ic.is_included_column = 0 AND c.is_nullable = 1)
           ORDER BY i.index_id),
         row_count = (SELECT SUM(p.row_count) FROM sys.dm_db_partition_stats p WHERE p.object_id = t.object_id AND p.index_id IN (0,1)),
         reserved_mb = (SELECT CAST(SUM(p.reserved_page_count) * 8 / 1024.0 AS decimal(18,2)) FROM sys.dm_db_partition_stats p WHERE p.object_id = t.object_id),
         t.is_memory_optimized, t.temporal_type_desc
  FROM sys.tables t JOIN sys.schemas s ON s.schema_id = t.schema_id
  WHERE t.is_ms_shipped = 0
)
SELECT
  (SELECT COUNT(*) FROM t)                                                   AS table_count,
  (SELECT COUNT(*) FROM t WHERE has_pk = 0)                                  AS tables_without_pk,
  (SELECT COUNT(*) FROM t WHERE has_pk = 0 AND unique_notnull_index IS NULL) AS tables_without_pk_or_unique_notnull,
  (SELECT COUNT(*) FROM t WHERE is_heap = 1)                                 AS heap_count,
  (SELECT COUNT(*) FROM t WHERE has_pk = 1 AND is_heap = 1)                  AS pk_nonclustered_on_heap,
  (SELECT SUM(row_count) FROM t WHERE has_pk = 0)                            AS rows_in_tables_without_pk,
  (SELECT object, row_count, reserved_mb, is_heap, unique_index_count,
          candidate_unique_index = unique_notnull_index,
          verdict_hint = CASE WHEN unique_notnull_index IS NOT NULL THEN 'promote-unique-to-pk'
                              WHEN row_count = 0 THEN 'empty-add-pk' ELSE 'needs-natural-or-surrogate-key' END,
          is_memory_optimized, temporal_type_desc
   FROM t WHERE has_pk = 0 ORDER BY row_count DESC FOR JSON PATH)            AS tables
FOR JSON PATH, WITHOUT_ARRAY_WRAPPER;

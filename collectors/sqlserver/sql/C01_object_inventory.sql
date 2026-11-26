-- C01_object_inventory: objects by schema/type, per-table size and rows, top 50, LOB pages.
SET NOCOUNT ON;
WITH ps AS (
  SELECT p.object_id,
         SUM(CASE WHEN p.index_id IN (0,1) THEN p.row_count ELSE 0 END) AS row_count,
         SUM(p.reserved_page_count) * 8 / 1024.0    AS reserved_mb,
         SUM(p.used_page_count) * 8 / 1024.0        AS used_mb,
         SUM(CASE WHEN p.index_id IN (0,1) THEN p.in_row_data_page_count ELSE 0 END) * 8 / 1024.0 AS data_mb,
         SUM(p.lob_used_page_count) * 8 / 1024.0    AS lob_mb,
         SUM(p.row_overflow_used_page_count) * 8 / 1024.0 AS row_overflow_mb,
         MAX(CASE WHEN p.index_id = 0 THEN 1 ELSE 0 END) AS is_heap
  FROM sys.dm_db_partition_stats p GROUP BY p.object_id
),
tbl AS (
  SELECT s.name + '.' + t.name AS object, s.name AS schema_name,
         ps.row_count, ps.reserved_mb, ps.used_mb, ps.data_mb, ps.lob_mb, ps.row_overflow_mb,
         ps.is_heap, t.is_memory_optimized, t.temporal_type_desc, t.is_tracked_by_cdc,
         t.is_replicated, t.is_published, t.is_filetable,
         t.lock_escalation_desc, t.create_date, t.modify_date
  FROM sys.tables t JOIN sys.schemas s ON s.schema_id = t.schema_id
  LEFT JOIN ps ON ps.object_id = t.object_id
  WHERE t.is_ms_shipped = 0
)
SELECT
  (SELECT s.name AS schema_name, o.type_desc, COUNT(*) AS cnt
   FROM sys.objects o JOIN sys.schemas s ON s.schema_id = o.schema_id
   WHERE o.is_ms_shipped = 0 GROUP BY s.name, o.type_desc ORDER BY s.name, o.type_desc FOR JSON PATH) AS objects_by_schema_type,
  (SELECT COUNT(*) FROM tbl)                                       AS table_count,
  (SELECT SUM(row_count) FROM tbl)                                 AS total_rows,
  (SELECT CAST(SUM(reserved_mb) AS decimal(18,2)) FROM tbl)        AS total_reserved_mb,
  (SELECT CAST(SUM(lob_mb) AS decimal(18,2)) FROM tbl)             AS total_lob_mb,
  (SELECT COUNT(*) FROM sys.views v WHERE v.is_ms_shipped = 0)     AS view_count,
  (SELECT COUNT(*) FROM sys.procedures p WHERE p.is_ms_shipped = 0) AS procedure_count,
  (SELECT COUNT(*) FROM sys.objects o WHERE o.type IN ('FN','IF','TF','AF','FS','FT') AND o.is_ms_shipped = 0) AS function_count,
  (SELECT COUNT(*) FROM sys.triggers tr WHERE tr.is_ms_shipped = 0) AS trigger_count,
  (SELECT COUNT(*) FROM sys.sequences)                             AS sequence_count,
  (SELECT COUNT(*) FROM sys.synonyms)                              AS synonym_count,
  (SELECT COUNT(*) FROM sys.types WHERE is_user_defined = 1)       AS user_type_count,
  (SELECT COUNT(*) FROM tbl WHERE is_heap = 1)                     AS heap_count,
  (SELECT COUNT(*) FROM tbl WHERE is_memory_optimized = 1)         AS memory_optimized_count,
  (SELECT COUNT(*) FROM tbl WHERE temporal_type_desc <> 'NON_TEMPORAL_TABLE') AS temporal_count,
  (SELECT COUNT(*) FROM tbl WHERE lob_mb > 0)                      AS tables_with_lob_pages,
  (SELECT TOP 50 object, row_count,
          reserved_mb = CAST(reserved_mb AS decimal(18,2)), used_mb = CAST(used_mb AS decimal(18,2)),
          data_mb = CAST(data_mb AS decimal(18,2)), lob_mb = CAST(lob_mb AS decimal(18,2)),
          row_overflow_mb = CAST(row_overflow_mb AS decimal(18,2)),
          is_heap, is_memory_optimized, temporal_type_desc, is_tracked_by_cdc, is_replicated
   FROM tbl ORDER BY reserved_mb DESC FOR JSON PATH)               AS top_tables_by_size,
  (SELECT object, row_count, reserved_mb = CAST(reserved_mb AS decimal(18,2)),
          lob_mb = CAST(lob_mb AS decimal(18,2)), is_heap, is_memory_optimized,
          temporal_type_desc, is_tracked_by_cdc, is_replicated, is_published, is_filetable,
          create_date, modify_date
   FROM tbl ORDER BY object FOR JSON PATH)                         AS tables
FOR JSON PATH, WITHOUT_ARRAY_WRAPPER;

-- C12_cdc_prereqs: readiness for DMS / Striim CDC (MS-CDC or MS-Replication log reader). Parts: __log (VLF), __msdb (backups, agent).
SET NOCOUNT ON;
SELECT
  (SELECT d.is_cdc_enabled FROM sys.databases d WHERE d.database_id = DB_ID()) AS is_cdc_enabled,
  (SELECT d.recovery_model_desc FROM sys.databases d WHERE d.database_id = DB_ID()) AS recovery_model,
  (SELECT d.log_reuse_wait_desc FROM sys.databases d WHERE d.database_id = DB_ID()) AS log_reuse_wait,
  (SELECT d.is_published FROM sys.databases d WHERE d.database_id = DB_ID()) AS is_published,
  (SELECT d.is_merge_published FROM sys.databases d WHERE d.database_id = DB_ID()) AS is_merge_published,
  (SELECT d.is_distributor FROM sys.databases d WHERE d.database_id = DB_ID()) AS is_distributor,
  (SELECT CASE WHEN DB_ID('distribution') IS NOT NULL THEN 1 ELSE 0 END) AS distribution_db_exists,
  (SELECT d.snapshot_isolation_state_desc FROM sys.databases d WHERE d.database_id = DB_ID()) AS snapshot_isolation,
  (SELECT d.is_read_committed_snapshot_on FROM sys.databases d WHERE d.database_id = DB_ID()) AS is_rcsi_on,
  (SELECT COUNT(*) FROM sys.tables WHERE is_tracked_by_cdc = 1) AS cdc_tracked_tables,
  (SELECT CASE WHEN OBJECT_ID('cdc.change_tables') IS NOT NULL THEN 1 ELSE 0 END) AS cdc_schema_present,
  (SELECT total_log_size_in_bytes FROM sys.dm_db_log_space_usage) AS log_size_bytes,
  (SELECT used_log_space_in_bytes FROM sys.dm_db_log_space_usage) AS log_used_bytes,
  (SELECT used_log_space_in_percent FROM sys.dm_db_log_space_usage) AS log_used_pct,
  (SELECT COUNT(*) FROM sys.tables t WHERE NOT EXISTS (SELECT 1 FROM sys.indexes i WHERE i.object_id = t.object_id AND i.is_primary_key = 1)) AS tables_without_pk,
  (SELECT COUNT(DISTINCT c.object_id) FROM sys.columns c JOIN sys.tables t ON t.object_id = c.object_id JOIN sys.types ty ON ty.user_type_id = c.user_type_id
   WHERE c.max_length = -1 OR ty.name IN ('xml','text','ntext','image','geography','geometry','hierarchyid')) AS tables_with_lob_columns,
  (SELECT (SELECT object = s.name + '.' + t.name,
                  lob_columns = (SELECT COUNT(*) FROM sys.columns c JOIN sys.types ty ON ty.user_type_id = c.user_type_id
                                 WHERE c.object_id = t.object_id AND (c.max_length = -1 OR ty.name IN ('xml','text','ntext','image','geography','geometry','hierarchyid'))),
                  lob_bytes = (SELECT SUM(ps.lob_used_page_count) * 8192 FROM sys.dm_db_partition_stats ps WHERE ps.object_id = t.object_id)
           FROM sys.tables t JOIN sys.schemas s ON s.schema_id = t.schema_id
           WHERE EXISTS (SELECT 1 FROM sys.columns c JOIN sys.types ty ON ty.user_type_id = c.user_type_id
                         WHERE c.object_id = t.object_id AND (c.max_length = -1 OR ty.name IN ('xml','text','ntext','image','geography','geometry','hierarchyid')))
           FOR JSON PATH)) AS lob_tables,
  (SELECT COUNT(DISTINCT object_id) FROM sys.computed_columns) AS tables_with_computed_columns,
  (SELECT COUNT(DISTINCT object_id) FROM sys.identity_columns) AS tables_with_identity,
  (SELECT COUNT(*) FROM sys.tables WHERE is_memory_optimized = 1) AS memory_optimized_tables_not_cdc_capable,
  (SELECT COUNT(*) FROM sys.tables WHERE temporal_type = 2) AS temporal_tables,
  (SELECT COUNT(*) FROM sys.tables t WHERE t.is_tracked_by_cdc = 0 AND EXISTS (SELECT 1 FROM sys.columns c WHERE c.object_id = t.object_id AND c.is_sparse = 1)) AS tables_with_sparse_columns,
  CAST(SERVERPROPERTY('IsHadrEnabled') AS int) AS is_hadr_enabled,
  (SELECT CAST(SERVERPROPERTY('EngineEdition') AS int)) AS engine_edition,
  CASE WHEN CAST(SERVERPROPERTY('EngineEdition') AS int) = 5 THEN 'Azure SQL DB: no SQL Agent; MS-CDC jobs are internal; MS-Replication publisher unsupported' ELSE NULL END AS azure_note,
  (SELECT (SELECT severity, code, message, count FROM (
     SELECT 'high' AS severity, 'RECOVERY_SIMPLE_FOR_REPLICATION_CDC' AS code, 'MS-Replication-based CDC (DMS default) needs FULL or BULK_LOGGED recovery; MS-CDC works with SIMPLE' AS message, 1 AS count
       FROM sys.databases WHERE database_id = DB_ID() AND recovery_model = 3
     UNION ALL SELECT 'medium', 'NO_PK_TABLES_FOR_CDC', 'DMS captures PK-less tables but cannot apply UPDATE/DELETE reliably; add a key first', COUNT(*) FROM sys.tables t WHERE NOT EXISTS (SELECT 1 FROM sys.indexes i WHERE i.object_id = t.object_id AND i.is_primary_key = 1) HAVING COUNT(*) > 0
     UNION ALL SELECT 'medium', 'LOB_TABLES', 'LOB columns need LOB mode settings (limited vs full) and slow CDC apply', COUNT(DISTINCT c.object_id) FROM sys.columns c WHERE c.max_length = -1 HAVING COUNT(DISTINCT c.object_id) > 0
     UNION ALL SELECT 'high', 'MEMORY_OPTIMIZED_NOT_CDC', 'In-memory tables are not supported by MS-CDC or transactional replication', COUNT(*) FROM sys.tables WHERE is_memory_optimized = 1 HAVING COUNT(*) > 0
     UNION ALL SELECT 'low', 'IDENTITY_TABLES', 'Identity columns: DMS needs identity insert handling; on CockroachDB reseed sequences or switch to UUID', COUNT(DISTINCT object_id) FROM sys.identity_columns HAVING COUNT(*) > 0
  ) f FOR JSON PATH)) AS _flags
FOR JSON PATH, WITHOUT_ARRAY_WRAPPER;

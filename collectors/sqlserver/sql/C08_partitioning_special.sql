-- C08_partitioning_special: partitioning, temporal, in-memory, columnstore, broker, synonyms, CDC/CT, security features.
-- 2016+. Parts that need server scope (linked servers) or 2022 (ledger) are in C08__server.sql / C08__ledger.sql.
SET NOCOUNT ON;
SELECT
  (SELECT COUNT(*) FROM sys.partition_functions) AS partition_functions,
  (SELECT COUNT(*) FROM sys.partition_schemes)   AS partition_schemes,
  (SELECT (SELECT pf.name AS function_name, pf.type_desc, pf.boundary_value_on_right, pf.fanout AS boundary_count,
                  (SELECT COUNT(*) FROM sys.partition_schemes ps WHERE ps.function_id = pf.function_id) AS schemes
           FROM sys.partition_functions pf FOR JSON PATH)) AS functions,
  (SELECT (SELECT object = s.name + '.' + t.name, ps.name AS scheme_name,
                  partitions = (SELECT COUNT(*) FROM sys.partitions p WHERE p.object_id = t.object_id AND p.index_id IN (0,1))
           FROM sys.tables t JOIN sys.schemas s ON s.schema_id = t.schema_id
           JOIN sys.indexes i ON i.object_id = t.object_id AND i.index_id IN (0,1)
           JOIN sys.partition_schemes ps ON ps.data_space_id = i.data_space_id
           FOR JSON PATH)) AS partitioned_tables,
  (SELECT (SELECT fg.name, fg.type_desc, fg.is_default, fg.is_read_only,
                  files = (SELECT COUNT(*) FROM sys.database_files f WHERE f.data_space_id = fg.data_space_id)
           FROM sys.filegroups fg FOR JSON PATH)) AS filegroups,
  (SELECT (SELECT object = s.name + '.' + t.name, t.temporal_type_desc,
                  history_table = (SELECT hs.name + '.' + h.name FROM sys.tables h JOIN sys.schemas hs ON hs.schema_id = h.schema_id WHERE h.object_id = t.history_table_id)
           FROM sys.tables t JOIN sys.schemas s ON s.schema_id = t.schema_id
           WHERE t.temporal_type = 2 FOR JSON PATH)) AS temporal_tables,
  (SELECT (SELECT object = s.name + '.' + t.name, t.durability_desc
           FROM sys.tables t JOIN sys.schemas s ON s.schema_id = t.schema_id
           WHERE t.is_memory_optimized = 1 FOR JSON PATH)) AS memory_optimized_tables,
  (SELECT COUNT(*) FROM sys.sql_modules m WHERE m.uses_native_compilation = 1) AS natively_compiled_modules,
  (SELECT (SELECT object = s.name + '.' + o.name, i.name AS index_name, i.type_desc
           FROM sys.indexes i JOIN sys.objects o ON o.object_id = i.object_id JOIN sys.schemas s ON s.schema_id = o.schema_id
           WHERE i.type IN (5,6) FOR JSON PATH)) AS columnstore_indexes,
  (SELECT (SELECT object = s.name + '.' + t.name, t.is_filetable,
                  filestream_columns = (SELECT COUNT(*) FROM sys.columns c WHERE c.object_id = t.object_id AND c.is_filestream = 1)
           FROM sys.tables t JOIN sys.schemas s ON s.schema_id = t.schema_id
           WHERE t.is_filetable = 1 OR EXISTS (SELECT 1 FROM sys.columns c WHERE c.object_id = t.object_id AND c.is_filestream = 1)
           FOR JSON PATH)) AS filestream_tables,
  (SELECT d.is_broker_enabled FROM sys.databases d WHERE d.database_id = DB_ID()) AS is_broker_enabled,
  (SELECT COUNT(*) FROM sys.service_queues WHERE is_ms_shipped = 0) AS broker_queues,
  (SELECT COUNT(*) FROM sys.services WHERE name NOT LIKE 'http://schemas.microsoft.com/SQL/%') AS broker_services,
  (SELECT (SELECT object = s.name + '.' + sy.name, sy.base_object_name,
                  parts = LEN(sy.base_object_name) - LEN(REPLACE(sy.base_object_name, '.', '')) + 1,
                  is_cross_db = CASE WHEN PARSENAME(sy.base_object_name, 3) IS NOT NULL AND PARSENAME(sy.base_object_name, 3) <> DB_NAME() THEN 1 ELSE 0 END,
                  is_linked = CASE WHEN PARSENAME(sy.base_object_name, 4) IS NOT NULL THEN 1 ELSE 0 END
           FROM sys.synonyms sy JOIN sys.schemas s ON s.schema_id = sy.schema_id FOR JSON PATH)) AS synonyms,
  (SELECT (SELECT object = s.name + '.' + v.name
           FROM sys.views v JOIN sys.schemas s ON s.schema_id = v.schema_id
           WHERE EXISTS (SELECT 1 FROM sys.indexes i WHERE i.object_id = v.object_id AND i.index_id = 1)
           FOR JSON PATH)) AS indexed_views,
  (SELECT COUNT(*) FROM sys.tables t WHERE t.is_tracked_by_cdc = 1) AS cdc_tracked_tables,
  (SELECT COUNT(*) FROM sys.change_tracking_tables) AS change_tracking_tables,
  (SELECT COUNT(*) FROM sys.tables t WHERE t.is_replicated = 1 OR t.is_published = 1 OR t.is_merge_published = 1) AS replicated_tables,
  (SELECT COUNT(*) FROM sys.fulltext_catalogs) AS fulltext_catalogs,
  (SELECT COUNT(*) FROM sys.fulltext_indexes) AS fulltext_indexes,
  (SELECT COUNT(*) FROM sys.column_encryption_keys) AS always_encrypted_keys,
  (SELECT COUNT(*) FROM sys.columns c WHERE c.encryption_type IS NOT NULL) AS always_encrypted_columns,
  (SELECT COUNT(*) FROM sys.masked_columns WHERE is_masked = 1) AS masked_columns,
  (SELECT COUNT(*) FROM sys.security_policies) AS rls_policies,
  (SELECT COUNT(*) FROM sys.tables t WHERE t.is_node = 1 OR t.is_edge = 1) AS graph_tables,
  (SELECT (SELECT severity, code, message, count FROM (
     SELECT 'high' AS severity, 'TEMPORAL_TABLES' AS code, 'System-versioned temporal tables have no CockroachDB equivalent; model history explicitly' AS message,
            COUNT(*) AS count FROM sys.tables WHERE temporal_type = 2 HAVING COUNT(*) > 0
     UNION ALL SELECT 'high', 'FILESTREAM_FILETABLE', 'FILESTREAM/FileTable data must move to object storage with pointers', COUNT(*) FROM sys.tables WHERE is_filetable = 1 HAVING COUNT(*) > 0
     UNION ALL SELECT 'high', 'SERVICE_BROKER', 'Service Broker queues/services need an external messaging replacement', COUNT(*) FROM sys.service_queues WHERE is_ms_shipped = 0 HAVING COUNT(*) > 0
     UNION ALL SELECT 'medium', 'MEMORY_OPTIMIZED', 'In-memory OLTP tables become ordinary tables; re-check latency assumptions', COUNT(*) FROM sys.tables WHERE is_memory_optimized = 1 HAVING COUNT(*) > 0
     UNION ALL SELECT 'medium', 'PARTITIONED_TABLES', 'Partition schemes map to CockroachDB partitioning (Enterprise) or to no partitioning', COUNT(*) FROM sys.partition_schemes HAVING COUNT(*) > 0
     UNION ALL SELECT 'medium', 'INDEXED_VIEWS', 'Indexed views become materialized views with manual refresh', COUNT(*) FROM sys.views v WHERE EXISTS (SELECT 1 FROM sys.indexes i WHERE i.object_id = v.object_id AND i.index_id = 1) HAVING COUNT(*) > 0
     UNION ALL SELECT 'medium', 'ALWAYS_ENCRYPTED', 'Always Encrypted columns need client-side encryption redesign', COUNT(*) FROM sys.columns WHERE encryption_type IS NOT NULL HAVING COUNT(*) > 0
     UNION ALL SELECT 'low', 'GRAPH_TABLES', 'Graph node/edge tables become ordinary tables with FK joins', COUNT(*) FROM sys.tables WHERE is_node = 1 OR is_edge = 1 HAVING COUNT(*) > 0
  ) f FOR JSON PATH)) AS _flags
FOR JSON PATH, WITHOUT_ARRAY_WRAPPER;

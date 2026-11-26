-- C14_features_extensions: database-scoped feature usage. Server-scoped config in C14__server.sql.
SET NOCOUNT ON;
SELECT
  (SELECT COUNT(*) FROM sys.assemblies WHERE is_user_defined = 1) AS clr_assemblies,
  (SELECT COUNT(*) FROM sys.assembly_modules) AS clr_modules,
  (SELECT COUNT(*) FROM sys.fulltext_indexes) AS fulltext_indexes,
  (SELECT COUNT(*) FROM sys.xml_schema_collections WHERE schema_id <> 4) AS xml_schema_collections,
  (SELECT COUNT(*) FROM sys.xml_indexes) AS xml_indexes,
  (SELECT COUNT(*) FROM sys.spatial_indexes) AS spatial_indexes,
  (SELECT COUNT(*) FROM sys.sequences) AS sequences,
  (SELECT COUNT(*) FROM sys.identity_columns) AS identity_columns,
  (SELECT COUNT(*) FROM sys.tables WHERE temporal_type = 2) AS temporal_tables,
  (SELECT COUNT(*) FROM sys.tables WHERE is_memory_optimized = 1) AS memory_optimized_tables,
  (SELECT COUNT(*) FROM sys.tables WHERE is_external = 1) AS polybase_external_tables,
  (SELECT COUNT(*) FROM sys.external_data_sources) AS external_data_sources,
  (SELECT COUNT(*) FROM sys.dm_database_encryption_keys WHERE database_id = DB_ID()) AS tde_keys,
  (SELECT COUNT(*) FROM sys.column_encryption_keys) AS always_encrypted_keys,
  (SELECT COUNT(*) FROM sys.security_policies) AS rls_policies,
  (SELECT COUNT(*) FROM sys.masked_columns WHERE is_masked = 1) AS masked_columns,
  (SELECT COUNT(DISTINCT referenced_database_name) FROM sys.sql_expression_dependencies WHERE referenced_database_name IS NOT NULL AND referenced_database_name <> DB_NAME()) AS referenced_other_databases,
  (SELECT (SELECT db = referenced_database_name, refs = COUNT(*) FROM sys.sql_expression_dependencies
           WHERE referenced_database_name IS NOT NULL AND referenced_database_name <> DB_NAME() GROUP BY referenced_database_name FOR JSON PATH)) AS cross_database_references,
  (SELECT COUNT(*) FROM sys.sql_expression_dependencies WHERE referenced_server_name IS NOT NULL) AS four_part_references,
  (SELECT COUNT(*) FROM sys.sql_modules WHERE definition LIKE '%OPENJSON%' OR definition LIKE '%JSON_VALUE%' OR definition LIKE '%JSON_QUERY%' OR definition LIKE '%FOR JSON%' OR definition LIKE '%JSON_MODIFY%') AS modules_using_json,
  (SELECT COUNT(*) FROM sys.sql_modules WHERE definition LIKE '%.nodes(%' OR definition LIKE '%.value(%' OR definition LIKE '%FOR XML%' OR definition LIKE '%OPENXML%') AS modules_using_xml,
  (SELECT COUNT(*) FROM sys.sql_modules WHERE definition LIKE '%OPENQUERY%' OR definition LIKE '%OPENROWSET%' OR definition LIKE '%OPENDATASOURCE%') AS modules_using_openquery,
  (SELECT COUNT(*) FROM sys.sql_modules WHERE definition LIKE '%xp_cmdshell%' OR definition LIKE '%sp_OA%' OR definition LIKE '%xp_%') AS modules_using_xp,
  (SELECT COUNT(*) FROM sys.sql_modules WHERE definition LIKE '%sp_send_dbmail%') AS modules_using_dbmail,
  (SELECT COUNT(*) FROM sys.sql_modules WHERE definition LIKE '%CONTAINS(%' OR definition LIKE '%FREETEXT(%' OR definition LIKE '%CONTAINSTABLE%') AS modules_using_fulltext,
  (SELECT COUNT(*) FROM sys.sql_modules WHERE definition LIKE '%WITH (NOLOCK)%' OR definition LIKE '%READUNCOMMITTED%') AS modules_using_nolock,
  (SELECT COUNT(*) FROM sys.database_scoped_configurations) AS database_scoped_configurations,
  (SELECT (SELECT name, value = CAST(value AS nvarchar(100)) FROM sys.database_scoped_configurations FOR JSON PATH)) AS scoped_config_list,
  (SELECT (SELECT severity, code, message, count FROM (
     SELECT 'high' AS severity, 'CLR_ASSEMBLIES' AS code, 'CLR assemblies/modules must move to application code or CockroachDB UDFs where feasible' AS message, COUNT(*) AS count FROM sys.assemblies WHERE is_user_defined = 1 HAVING COUNT(*) > 0
     UNION ALL SELECT 'high', 'CROSS_DATABASE_REFERENCES', 'Cross-database three-part names: consolidate into one CockroachDB database or use schemas', COUNT(*) FROM sys.sql_expression_dependencies WHERE referenced_database_name IS NOT NULL AND referenced_database_name <> DB_NAME() HAVING COUNT(*) > 0
     UNION ALL SELECT 'high', 'LINKED_SERVER_QUERIES', 'Four-part names / OPENQUERY need application-side federation', COUNT(*) FROM sys.sql_expression_dependencies WHERE referenced_server_name IS NOT NULL HAVING COUNT(*) > 0
     UNION ALL SELECT 'high', 'FULLTEXT_SEARCH', 'Full-text CONTAINS/FREETEXT has no CockroachDB equivalent; use trigram/inverted indexes or external search', COUNT(*) FROM sys.fulltext_indexes HAVING COUNT(*) > 0
     UNION ALL SELECT 'high', 'XML_COLUMNS_OR_INDEXES', 'XML type and XQuery are unsupported; convert to JSONB or STRING', COUNT(*) FROM sys.columns c JOIN sys.types t ON t.user_type_id = c.user_type_id WHERE t.name = 'xml' HAVING COUNT(*) > 0
     UNION ALL SELECT 'medium', 'NOLOCK_HINTS', 'NOLOCK/READ UNCOMMITTED hints are ignored; SERIALIZABLE or READ COMMITTED semantics apply', COUNT(*) FROM sys.sql_modules WHERE definition LIKE '%NOLOCK%' OR definition LIKE '%READUNCOMMITTED%' HAVING COUNT(*) > 0
     UNION ALL SELECT 'medium', 'POLYBASE_EXTERNAL', 'External tables/data sources need ETL replacement', COUNT(*) FROM sys.tables WHERE is_external = 1 HAVING COUNT(*) > 0
     UNION ALL SELECT 'low', 'TDE_ENABLED', 'TDE maps to CockroachDB encryption at rest (self-hosted Enterprise) or Cloud default encryption', COUNT(*) FROM sys.dm_database_encryption_keys WHERE database_id = DB_ID() HAVING COUNT(*) > 0
  ) f FOR JSON PATH)) AS _flags
FOR JSON PATH, WITHOUT_ARRAY_WRAPPER;

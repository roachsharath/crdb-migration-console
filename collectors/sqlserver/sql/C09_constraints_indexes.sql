-- C09_constraints_indexes: FKs, CHECKs, DEFAULTs, unique, index inventory. 2016+. Usage-based part in C09__usage.sql.
SET NOCOUNT ON;
SELECT
  (SELECT COUNT(*) FROM sys.foreign_keys) AS foreign_keys,
  (SELECT (SELECT fk.name AS constraint_name,
                  child = cs.name + '.' + ct.name, parent = ps.name + '.' + pt.name,
                  fk.delete_referential_action_desc AS on_delete, fk.update_referential_action_desc AS on_update,
                  fk.is_disabled, fk.is_not_trusted,
                  is_cross_schema = CASE WHEN cs.schema_id <> ps.schema_id THEN 1 ELSE 0 END,
                  columns = (SELECT COUNT(*) FROM sys.foreign_key_columns fkc WHERE fkc.constraint_object_id = fk.object_id)
           FROM sys.foreign_keys fk
           JOIN sys.tables ct ON ct.object_id = fk.parent_object_id JOIN sys.schemas cs ON cs.schema_id = ct.schema_id
           JOIN sys.tables pt ON pt.object_id = fk.referenced_object_id JOIN sys.schemas ps ON ps.schema_id = pt.schema_id
           FOR JSON PATH)) AS foreign_key_list,
  (SELECT COUNT(*) FROM sys.check_constraints) AS check_constraints,
  (SELECT COUNT(*) FROM sys.check_constraints WHERE is_disabled = 1) AS check_constraints_disabled,
  (SELECT COUNT(*) FROM sys.check_constraints WHERE is_not_trusted = 1) AS check_constraints_untrusted,
  (SELECT COUNT(*) FROM sys.default_constraints) AS default_constraints,
  (SELECT (SELECT object = s.name + '.' + o.name + '.' + c.name, dc.definition
           FROM sys.default_constraints dc
           JOIN sys.objects o ON o.object_id = dc.parent_object_id JOIN sys.schemas s ON s.schema_id = o.schema_id
           JOIN sys.columns c ON c.object_id = dc.parent_object_id AND c.column_id = dc.parent_column_id
           WHERE dc.definition LIKE '%NEWID%' OR dc.definition LIKE '%NEWSEQUENTIALID%' OR dc.definition LIKE '%GETDATE%'
              OR dc.definition LIKE '%GETUTCDATE%' OR dc.definition LIKE '%SYSDATETIME%' OR dc.definition LIKE '%SYSUTCDATETIME%'
              OR dc.definition LIKE '%SUSER_SNAME%' OR dc.definition LIKE '%ORIGINAL_LOGIN%' OR dc.definition LIKE '%HOST_NAME%'
           FOR JSON PATH)) AS function_defaults,
  (SELECT COUNT(*) FROM sys.key_constraints WHERE type = 'UQ') AS unique_constraints,
  (SELECT COUNT(*) FROM sys.indexes WHERE is_unique = 1 AND is_primary_key = 0 AND is_unique_constraint = 0) AS unique_indexes,
  (SELECT (SELECT i.type_desc, count = COUNT(*) FROM sys.indexes i JOIN sys.objects o ON o.object_id = i.object_id
           WHERE o.is_ms_shipped = 0 AND o.type IN ('U','V') GROUP BY i.type_desc FOR JSON PATH)) AS index_types,
  (SELECT (SELECT object = s.name + '.' + o.name, i.name AS index_name, i.type_desc, i.is_unique, i.is_primary_key,
                  i.has_filter, i.filter_definition, i.fill_factor, i.is_disabled, i.is_padded,
                  key_columns = (SELECT COUNT(*) FROM sys.index_columns ic WHERE ic.object_id = i.object_id AND ic.index_id = i.index_id AND ic.is_included_column = 0),
                  included_columns = (SELECT COUNT(*) FROM sys.index_columns ic WHERE ic.object_id = i.object_id AND ic.index_id = i.index_id AND ic.is_included_column = 1)
           FROM sys.indexes i JOIN sys.objects o ON o.object_id = i.object_id JOIN sys.schemas s ON s.schema_id = o.schema_id
           WHERE o.is_ms_shipped = 0 AND o.type IN ('U','V') AND i.type <> 0
           ORDER BY s.name, o.name, i.index_id FOR JSON PATH)) AS index_list,
  (SELECT MAX(k) FROM (SELECT COUNT(*) AS k FROM sys.index_columns ic WHERE ic.is_included_column = 0 GROUP BY ic.object_id, ic.index_id) x) AS max_key_columns,
  (SELECT (SELECT object = s.name + '.' + t.name, indexes = COUNT(*)
           FROM sys.indexes i JOIN sys.tables t ON t.object_id = i.object_id JOIN sys.schemas s ON s.schema_id = t.schema_id
           WHERE i.type <> 0 GROUP BY s.name, t.name HAVING COUNT(*) >= 10 ORDER BY COUNT(*) DESC FOR JSON PATH)) AS heavily_indexed_tables,
  (SELECT (SELECT severity, code, message, count FROM (
     SELECT 'high' AS severity, 'CASCADING_FKS' AS code, 'CockroachDB supports ON DELETE/UPDATE CASCADE, SET NULL, SET DEFAULT; verify cascade depth and write amplification' AS message,
            COUNT(*) AS count FROM sys.foreign_keys WHERE delete_referential_action <> 0 OR update_referential_action <> 0 HAVING COUNT(*) > 0
     UNION ALL SELECT 'medium', 'UNTRUSTED_OR_DISABLED_FKS', 'Untrusted/disabled FKs may hide orphan rows that will fail FK creation on the target', COUNT(*) FROM sys.foreign_keys WHERE is_not_trusted = 1 OR is_disabled = 1 HAVING COUNT(*) > 0
     UNION ALL SELECT 'medium', 'FILTERED_INDEXES', 'Filtered indexes map to partial indexes; re-check predicates', COUNT(*) FROM sys.indexes WHERE has_filter = 1 HAVING COUNT(*) > 0
     UNION ALL SELECT 'high', 'XML_SPATIAL_FULLTEXT_INDEXES', 'XML, spatial and full-text indexes have no direct equivalent (spatial: inverted index; full-text: none)', COUNT(*) FROM sys.indexes WHERE type IN (3,4) HAVING COUNT(*) > 0
     UNION ALL SELECT 'medium', 'COLUMNSTORE_INDEXES', 'Columnstore indexes are dropped; analytics queries need review', COUNT(*) FROM sys.indexes WHERE type IN (5,6) HAVING COUNT(*) > 0
     UNION ALL SELECT 'low', 'FUNCTION_DEFAULTS', 'Defaults using NEWID/GETDATE/SUSER_SNAME map to gen_random_uuid()/now()/current_user; NEWSEQUENTIALID must become a random UUID', COUNT(*) FROM sys.default_constraints WHERE definition LIKE '%NEWID%' OR definition LIKE '%NEWSEQUENTIALID%' OR definition LIKE '%DATE%' OR definition LIKE '%SUSER%' HAVING COUNT(*) > 0
  ) f FOR JSON PATH)) AS _flags
FOR JSON PATH, WITHOUT_ARRAY_WRAPPER;

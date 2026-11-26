-- C06_sequences: sequences and identity current values (must be re-read at Finalize for setval).
SET NOCOUNT ON;
SELECT
  (SELECT COUNT(*) FROM sys.sequences)                                       AS sequence_count,
  (SELECT COUNT(*) FROM sys.identity_columns ic JOIN sys.tables t ON t.object_id = ic.object_id WHERE t.is_ms_shipped = 0) AS identity_column_count,
  (SELECT object = s.name + '.' + q.name, data_type = TYPE_NAME(q.system_type_id),
          start_value = CAST(q.start_value AS bigint), increment = CAST(q.increment AS bigint),
          minimum_value = CAST(q.minimum_value AS bigint), maximum_value = CAST(q.maximum_value AS bigint),
          current_value = CAST(q.current_value AS bigint), is_cycling = q.is_cycling,
          is_cached = q.is_cached, cache_size = q.cache_size, is_exhausted = q.is_exhausted,
          used_by_defaults = (SELECT COUNT(*) FROM sys.default_constraints dc WHERE dc.definition LIKE '%NEXT VALUE FOR%' + q.name + '%')
   FROM sys.sequences q JOIN sys.schemas s ON s.schema_id = q.schema_id ORDER BY object FOR JSON PATH) AS sequences,
  (SELECT object = s.name + '.' + t.name, column_name = ic.name, data_type = TYPE_NAME(ic.system_type_id),
          seed_value = CAST(ic.seed_value AS bigint), increment_value = CAST(ic.increment_value AS bigint),
          last_value = CAST(ic.last_value AS bigint), is_not_for_replication = ic.is_not_for_replication,
          is_pk = CASE WHEN EXISTS (SELECT 1 FROM sys.index_columns x JOIN sys.indexes i ON i.object_id = x.object_id AND i.index_id = x.index_id
                                   WHERE x.object_id = ic.object_id AND x.column_id = ic.column_id AND i.is_primary_key = 1) THEN 1 ELSE 0 END,
          pct_of_int4 = CASE WHEN TYPE_NAME(ic.system_type_id) = 'int' THEN CAST(CAST(ic.last_value AS bigint) * 100.0 / 2147483647 AS decimal(6,2)) END
   FROM sys.identity_columns ic JOIN sys.tables t ON t.object_id = ic.object_id JOIN sys.schemas s ON s.schema_id = t.schema_id
   WHERE t.is_ms_shipped = 0 ORDER BY object FOR JSON PATH)                  AS identity_columns
FOR JSON PATH, WITHOUT_ARRAY_WRAPPER;

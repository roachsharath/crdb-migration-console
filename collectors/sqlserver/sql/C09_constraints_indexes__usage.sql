-- C09 part "usage": unused indexes since last restart. Needs VIEW DATABASE STATE; blanked otherwise.
SET NOCOUNT ON;
SELECT
  (SELECT sqlserver_start_time FROM sys.dm_os_sys_info) AS stats_since,
  (SELECT COUNT(*) FROM sys.indexes i JOIN sys.objects o ON o.object_id = i.object_id
     LEFT JOIN sys.dm_db_index_usage_stats u ON u.object_id = i.object_id AND u.index_id = i.index_id AND u.database_id = DB_ID()
   WHERE o.is_ms_shipped = 0 AND i.type = 2 AND i.is_primary_key = 0 AND i.is_unique = 0
     AND ISNULL(u.user_seeks,0) + ISNULL(u.user_scans,0) + ISNULL(u.user_lookups,0) = 0) AS unused_nonclustered_indexes,
  (SELECT (SELECT TOP 100 object = s.name + '.' + o.name, i.name AS index_name, user_updates = ISNULL(u.user_updates,0)
           FROM sys.indexes i JOIN sys.objects o ON o.object_id = i.object_id JOIN sys.schemas s ON s.schema_id = o.schema_id
           LEFT JOIN sys.dm_db_index_usage_stats u ON u.object_id = i.object_id AND u.index_id = i.index_id AND u.database_id = DB_ID()
           WHERE o.is_ms_shipped = 0 AND i.type = 2 AND i.is_primary_key = 0 AND i.is_unique = 0
             AND ISNULL(u.user_seeks,0) + ISNULL(u.user_scans,0) + ISNULL(u.user_lookups,0) = 0
           ORDER BY ISNULL(u.user_updates,0) DESC FOR JSON PATH)) AS unused_index_list
FOR JSON PATH, WITHOUT_ARRAY_WRAPPER;

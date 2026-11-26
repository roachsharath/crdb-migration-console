-- C11_workload: DML per table, perf counters, sessions, blocking. Needs VIEW DATABASE STATE (+ VIEW SERVER STATE for counters).
-- Statement-level parts: C11__querystore.sql (preferred), C11__dmv.sql (fallback), C11__waits.sql.
SET NOCOUNT ON;
SELECT
  (SELECT sqlserver_start_time FROM sys.dm_os_sys_info) AS stats_since,
  DATEDIFF(HOUR, (SELECT sqlserver_start_time FROM sys.dm_os_sys_info), SYSDATETIME()) AS window_hours,
  (SELECT (SELECT TOP 200 object = s.name + '.' + t.name,
                  user_seeks = SUM(ISNULL(u.user_seeks,0)), user_scans = SUM(ISNULL(u.user_scans,0)),
                  user_lookups = SUM(ISNULL(u.user_lookups,0)), user_updates = SUM(ISNULL(u.user_updates,0))
           FROM sys.tables t JOIN sys.schemas s ON s.schema_id = t.schema_id
           LEFT JOIN sys.dm_db_index_usage_stats u ON u.object_id = t.object_id AND u.database_id = DB_ID()
           GROUP BY s.name, t.name ORDER BY SUM(ISNULL(u.user_updates,0)) DESC FOR JSON PATH)) AS table_usage,
  (SELECT (SELECT TOP 200 object = s.name + '.' + t.name,
                  inserts = SUM(os.leaf_insert_count), updates = SUM(os.leaf_update_count), deletes = SUM(os.leaf_delete_count),
                  row_lock_waits = SUM(os.row_lock_wait_count), row_lock_wait_ms = SUM(os.row_lock_wait_in_ms),
                  page_lock_waits = SUM(os.page_lock_wait_count)
           FROM sys.dm_db_index_operational_stats(DB_ID(), NULL, NULL, NULL) os
           JOIN sys.tables t ON t.object_id = os.object_id JOIN sys.schemas s ON s.schema_id = t.schema_id
           WHERE os.index_id IN (0,1)
           GROUP BY s.name, t.name ORDER BY SUM(os.leaf_insert_count + os.leaf_update_count + os.leaf_delete_count) DESC
           FOR JSON PATH)) AS table_dml,
  (SELECT (SELECT counter = RTRIM(counter_name), instance = RTRIM(instance_name), value = cntr_value, type = cntr_type
           FROM sys.dm_os_performance_counters
           WHERE (RTRIM(counter_name) IN ('Batch Requests/sec','User Connections','Page life expectancy','SQL Compilations/sec','Deadlocks/sec','Lock Waits/sec')
                  AND (instance_name = '' OR RTRIM(instance_name) = '_Total'))
              OR (RTRIM(counter_name) IN ('Transactions/sec','Log Bytes Flushed/sec','Log Flushes/sec','Write Transactions/sec','Active Transactions')
                  AND RTRIM(instance_name) = DB_NAME())
           FOR JSON PATH)) AS perf_counters,
  (SELECT COUNT(*) FROM sys.dm_exec_sessions WHERE is_user_process = 1) AS user_sessions,
  (SELECT COUNT(*) FROM sys.dm_exec_sessions WHERE is_user_process = 1 AND database_id = DB_ID()) AS sessions_in_this_db,
  (SELECT (SELECT program = LEFT(ISNULL(program_name,'?'), 60), sessions = COUNT(*)
           FROM sys.dm_exec_sessions WHERE is_user_process = 1 GROUP BY LEFT(ISNULL(program_name,'?'), 60) ORDER BY COUNT(*) DESC FOR JSON PATH)) AS sessions_by_program,
  (SELECT COUNT(*) FROM sys.dm_exec_requests WHERE blocking_session_id <> 0) AS blocked_requests_now,
  (SELECT COUNT(DISTINCT blocking_session_id) FROM sys.dm_exec_requests WHERE blocking_session_id <> 0) AS blocking_sessions_now,
  (SELECT MAX(total_elapsed_time) FROM sys.dm_exec_requests WHERE session_id <> @@SPID AND database_id = DB_ID()) AS longest_running_request_ms,
  (SELECT (SELECT severity, code, message, count FROM (
     SELECT 'medium' AS severity, 'ROW_LOCK_CONTENTION' AS code, 'Tables with heavy row-lock waits: expect SERIALIZABLE retries or evaluate READ COMMITTED on CockroachDB' AS message,
            COUNT(*) AS count FROM (SELECT os.object_id FROM sys.dm_db_index_operational_stats(DB_ID(), NULL, NULL, NULL) os WHERE os.index_id IN (0,1)
                                    GROUP BY os.object_id HAVING SUM(os.row_lock_wait_in_ms) > 60000) x HAVING COUNT(*) > 0
     UNION ALL SELECT 'low', 'BLOCKING_NOW', 'Blocking observed at collection time; capture a longer window before sizing', COUNT(*) FROM sys.dm_exec_requests WHERE blocking_session_id <> 0 HAVING COUNT(*) > 0
  ) f FOR JSON PATH)) AS _flags
FOR JSON PATH, WITHOUT_ARRAY_WRAPPER;

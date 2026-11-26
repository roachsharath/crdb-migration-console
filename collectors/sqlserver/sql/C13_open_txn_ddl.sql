-- C13_open_txn_ddl: open transactions, blocking, DDL churn, DDL triggers. Needs VIEW DATABASE STATE. Agent jobs in C13__msdb.sql.
SET NOCOUNT ON;
SELECT
  (SELECT COUNT(*) FROM sys.dm_tran_database_transactions dt JOIN sys.dm_tran_active_transactions t ON t.transaction_id = dt.transaction_id
   WHERE dt.database_id = DB_ID() AND dt.database_transaction_state IN (3,4)) AS open_transactions,
  (SELECT MIN(t.transaction_begin_time) FROM sys.dm_tran_database_transactions dt JOIN sys.dm_tran_active_transactions t ON t.transaction_id = dt.transaction_id
   WHERE dt.database_id = DB_ID() AND dt.database_transaction_state IN (3,4)) AS oldest_transaction_begin,
  (SELECT DATEDIFF(SECOND, MIN(t.transaction_begin_time), SYSDATETIME()) FROM sys.dm_tran_database_transactions dt JOIN sys.dm_tran_active_transactions t ON t.transaction_id = dt.transaction_id
   WHERE dt.database_id = DB_ID() AND dt.database_transaction_state IN (3,4)) AS oldest_transaction_age_s,
  (SELECT (SELECT TOP 20 t.transaction_id, t.name, t.transaction_begin_time, t.transaction_type, t.dtc_state,
                  log_bytes = dt.database_transaction_log_bytes_used, log_records = dt.database_transaction_log_record_count
           FROM sys.dm_tran_database_transactions dt JOIN sys.dm_tran_active_transactions t ON t.transaction_id = dt.transaction_id
           WHERE dt.database_id = DB_ID() AND dt.database_transaction_state IN (3,4)
           ORDER BY t.transaction_begin_time FOR JSON PATH)) AS open_transaction_list,
  (SELECT COUNT(*) FROM sys.dm_tran_active_transactions WHERE dtc_state <> 0 OR transaction_type = 4) AS distributed_transactions,
  (SELECT COUNT(*) FROM sys.dm_exec_requests WHERE blocking_session_id <> 0) AS blocked_requests_now,
  (SELECT (SELECT type_desc, count = COUNT(*) FROM sys.objects WHERE is_ms_shipped = 0 AND modify_date >= DATEADD(DAY, -7, GETDATE()) GROUP BY type_desc FOR JSON PATH)) AS ddl_last_7d,
  (SELECT (SELECT type_desc, count = COUNT(*) FROM sys.objects WHERE is_ms_shipped = 0 AND modify_date >= DATEADD(DAY, -30, GETDATE()) GROUP BY type_desc FOR JSON PATH)) AS ddl_last_30d,
  (SELECT COUNT(*) FROM sys.objects WHERE is_ms_shipped = 0 AND create_date >= DATEADD(DAY, -30, GETDATE())) AS objects_created_last_30d,
  (SELECT COUNT(*) FROM sys.triggers WHERE parent_class = 0) AS ddl_triggers,
  (SELECT (SELECT name, is_disabled FROM sys.triggers WHERE parent_class = 0 FOR JSON PATH)) AS ddl_trigger_list,
  (SELECT (SELECT severity, code, message, count FROM (
     SELECT 'medium' AS severity, 'LONG_OPEN_TRANSACTION' AS code, 'Transactions open longer than 10 minutes delay CDC start points and full-load consistency' AS message, COUNT(*) AS count
       FROM sys.dm_tran_database_transactions dt JOIN sys.dm_tran_active_transactions t ON t.transaction_id = dt.transaction_id
       WHERE dt.database_id = DB_ID() AND dt.database_transaction_state IN (3,4) AND t.transaction_begin_time < DATEADD(MINUTE, -10, SYSDATETIME()) HAVING COUNT(*) > 0
     UNION ALL SELECT 'medium', 'FREQUENT_DDL', 'Objects modified in the last 7 days: DDL during replication breaks CDC; plan a DDL freeze', COUNT(*) FROM sys.objects WHERE is_ms_shipped = 0 AND type IN ('U','V') AND modify_date >= DATEADD(DAY, -7, GETDATE()) HAVING COUNT(*) > 0
     UNION ALL SELECT 'high', 'DISTRIBUTED_TRANSACTIONS', 'MSDTC/XA transactions have no CockroachDB equivalent; redesign as single-database or saga', COUNT(*) FROM sys.dm_tran_active_transactions WHERE dtc_state <> 0 OR transaction_type = 4 HAVING COUNT(*) > 0
  ) f FOR JSON PATH)) AS _flags
FOR JSON PATH, WITHOUT_ARRAY_WRAPPER;

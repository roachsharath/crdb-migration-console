-- C11: workload from v$ views (no AWR licence needed). Set COLLECTOR_NO_SQL_TEXT=1 to drop text (wrapper substitutes &no_sql_text).
WITH app AS (SELECT username FROM dba_users WHERE oracle_maintained = 'N' AND username NOT IN ('RDSADMIN', 'RDSSEC', 'RDS_DATAGUARD', 'RDSCRYPTO', 'OPS$RDSDB')),
top_sql AS (
  SELECT s.sql_id, s.force_matching_signature, s.executions, ROUND(s.elapsed_time/1000) elapsed_ms,
         ROUND(s.cpu_time/1000) cpu_ms, s.buffer_gets, s.disk_reads, s.rows_processed,
         CASE WHEN s.executions > 0 THEN ROUND(s.elapsed_time/s.executions/1000, 2) END elapsed_per_exec_ms,
         CASE WHEN '&no_sql_text' = '1' THEN NULL ELSE SUBSTR(s.sql_text, 1, 1000) END sql_text, q.parsing_schema_name
  FROM v$sqlstats s LEFT JOIN v$sql q ON q.sql_id = s.sql_id AND q.child_number = 0
  WHERE (q.parsing_schema_name IN (SELECT username FROM app) OR q.parsing_schema_name IS NULL)
    AND NVL(q.parsing_schema_name, '-') <> USER)   -- leave out the collector's own queries
SELECT JSON_OBJECT(
  'window' VALUE 'since instance start / shared pool residency',
  'top_by_elapsed' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('sql_id' VALUE sql_id, 'signature' VALUE force_matching_signature,
      'executions' VALUE executions, 'elapsed_ms' VALUE elapsed_ms, 'cpu_ms' VALUE cpu_ms, 'buffer_gets' VALUE buffer_gets,
      'rows' VALUE rows_processed, 'elapsed_per_exec_ms' VALUE elapsed_per_exec_ms, 'sql_text' VALUE sql_text) RETURNING CLOB)
     FROM (SELECT * FROM top_sql ORDER BY elapsed_ms DESC FETCH FIRST 25 ROWS ONLY)),
  'top_by_executions' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('sql_id' VALUE sql_id, 'executions' VALUE executions,
      'elapsed_per_exec_ms' VALUE elapsed_per_exec_ms, 'rows' VALUE rows_processed, 'sql_text' VALUE sql_text) RETURNING CLOB)
     FROM (SELECT * FROM top_sql ORDER BY executions DESC FETCH FIRST 25 ROWS ONLY)),
  'long_running' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('sql_id' VALUE sql_id, 'executions' VALUE executions,
      'elapsed_per_exec_ms' VALUE elapsed_per_exec_ms, 'buffer_gets' VALUE buffer_gets, 'sql_text' VALUE sql_text) RETURNING CLOB)
     FROM (SELECT * FROM top_sql WHERE elapsed_per_exec_ms > 1000 ORDER BY elapsed_per_exec_ms DESC FETCH FIRST 25 ROWS ONLY)),
  'top_by_buffer_gets' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('sql_id' VALUE sql_id, 'buffer_gets' VALUE buffer_gets,
      'executions' VALUE executions, 'sql_text' VALUE sql_text) RETURNING CLOB)
     FROM (SELECT * FROM top_sql ORDER BY buffer_gets DESC FETCH FIRST 25 ROWS ONLY)),
  'dml_per_table' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE table_owner||'.'||table_name, 'inserts' VALUE inserts,
      'updates' VALUE updates, 'deletes' VALUE deletes, 'truncated' VALUE truncated, 'since' VALUE TO_CHAR(timestamp, 'YYYY-MM-DD')) RETURNING CLOB)
     FROM (SELECT * FROM dba_tab_modifications WHERE table_owner IN (SELECT username FROM app) AND partition_name IS NULL
           ORDER BY inserts + updates + deletes DESC FETCH FIRST 100 ROWS ONLY)),
  'sysstat' VALUE (SELECT JSON_OBJECTAGG(name VALUE value RETURNING CLOB) FROM v$sysstat
     WHERE name IN ('redo size','user commits','user rollbacks','physical reads','physical writes','execute count',
                    'parse count (hard)','parse count (total)','session logical reads','DB time','logons cumulative')),
  'instance_uptime_hours' VALUE (SELECT ROUND((SYSDATE - startup_time) * 24, 1) FROM v$instance),
  'sessions_by_status' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('type' VALUE type, 'status' VALUE status, 'count' VALUE cnt) RETURNING CLOB)
     FROM (SELECT type, status, COUNT(*) cnt FROM v$session GROUP BY type, status)),
  'user_session_count' VALUE (SELECT COUNT(*) FROM v$session WHERE type = 'USER'),
  'oldest_open_transaction' VALUE (SELECT JSON_OBJECT('start_time' VALUE MIN(start_time), 'open_count' VALUE COUNT(*),
      'max_undo_blocks' VALUE MAX(used_ublk)) FROM v$transaction),
  'redo_switches_per_hour_7d' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('hour' VALUE h, 'switches' VALUE c) ORDER BY h RETURNING CLOB)
     FROM (SELECT TO_CHAR(first_time, 'YYYY-MM-DD HH24') h, COUNT(*) c FROM v$log_history
           WHERE first_time > SYSDATE - 7 GROUP BY TO_CHAR(first_time, 'YYYY-MM-DD HH24'))),
  'redo_logs' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('group' VALUE group#, 'thread' VALUE thread#, 'bytes' VALUE bytes,
      'members' VALUE members, 'status' VALUE status) RETURNING CLOB) FROM v$log),
  'redo_bytes_per_hour_7d_est' VALUE (SELECT ROUND(COUNT(*) * AVG(l.bytes) / (7*24)) FROM v$log_history h CROSS JOIN (SELECT AVG(bytes) bytes FROM v$log) l
     WHERE h.first_time > SYSDATE - 7),
  'osstat' VALUE (SELECT JSON_OBJECTAGG(stat_name VALUE value RETURNING CLOB) FROM v$osstat
     WHERE stat_name IN ('NUM_CPUS','NUM_CPU_CORES','PHYSICAL_MEMORY_BYTES','LOAD','BUSY_TIME','IDLE_TIME')),
  'memory' VALUE JSON_OBJECT(
     'sga_bytes' VALUE (SELECT SUM(value) FROM v$sga),
     'pga_allocated_bytes' VALUE (SELECT value FROM v$pgastat WHERE name = 'total PGA allocated')),
  'limits' VALUE (SELECT JSON_OBJECTAGG(name VALUE value RETURNING CLOB) FROM v$parameter
     WHERE name IN ('processes','sessions','open_cursors','db_files','cursor_sharing','optimizer_mode','undo_retention')),
  'resource_limit' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('resource' VALUE resource_name, 'current' VALUE current_utilization,
      'max' VALUE max_utilization, 'limit' VALUE limit_value) RETURNING CLOB)
     FROM v$resource_limit WHERE resource_name IN ('processes','sessions','transactions'))
  RETURNING CLOB) AS section
FROM dual;

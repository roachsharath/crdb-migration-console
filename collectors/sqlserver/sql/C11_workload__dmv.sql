-- C11 part "dmv": plan-cache statement stats since restart (fallback when Query Store is off). Needs VIEW SERVER STATE.
SET NOCOUNT ON;
DECLARE @notext bit = 0; -- wrapper substitutes 1 when COLLECTOR_NO_SQL_TEXT=1
;WITH qs AS (
  SELECT qs.query_hash, executions = SUM(qs.execution_count),
         total_duration_ms = SUM(qs.total_elapsed_time) / 1000.0, total_cpu_ms = SUM(qs.total_worker_time) / 1000.0,
         total_logical_reads = SUM(qs.total_logical_reads), max_duration_ms = MAX(qs.max_elapsed_time) / 1000.0,
         sample_handle = MIN(qs.sql_handle), sample_start = MIN(qs.statement_start_offset), sample_end = MIN(qs.statement_end_offset)
  FROM sys.dm_exec_query_stats qs
  CROSS APPLY sys.dm_exec_plan_attributes(qs.plan_handle) pa
  WHERE pa.attribute = 'dbid' AND CAST(pa.value AS int) = DB_ID()
  GROUP BY qs.query_hash
), txt AS (
  SELECT q.*, avg_duration_ms = q.total_duration_ms / NULLIF(q.executions,0),
         sql_text = CASE WHEN @notext = 1 THEN NULL ELSE LEFT(SUBSTRING(st.text, (q.sample_start/2)+1,
                    ((CASE q.sample_end WHEN -1 THEN DATALENGTH(st.text) ELSE q.sample_end END - q.sample_start)/2)+1), 1000) END
  FROM qs q CROSS APPLY sys.dm_exec_sql_text(q.sample_handle) st
)
SELECT
  since = (SELECT sqlserver_start_time FROM sys.dm_os_sys_info),
  (SELECT COUNT(*) FROM txt) AS distinct_queries,
  (SELECT (SELECT TOP 25 executions, total_duration_ms, avg_duration_ms, total_cpu_ms, total_logical_reads, sql_text FROM txt ORDER BY total_duration_ms DESC FOR JSON PATH)) AS top_by_total_duration,
  (SELECT (SELECT TOP 25 executions, total_duration_ms, avg_duration_ms, sql_text FROM txt ORDER BY executions DESC FOR JSON PATH)) AS top_by_executions,
  (SELECT (SELECT TOP 25 executions, total_cpu_ms, avg_duration_ms, sql_text FROM txt ORDER BY total_cpu_ms DESC FOR JSON PATH)) AS top_by_cpu,
  (SELECT (SELECT TOP 25 executions, avg_duration_ms, max_duration_ms, sql_text FROM txt WHERE avg_duration_ms > 5000 ORDER BY avg_duration_ms DESC FOR JSON PATH)) AS long_running_avg_over_5s
FOR JSON PATH, WITHOUT_ARRAY_WRAPPER;

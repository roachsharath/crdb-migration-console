-- C11 part "querystore": top statements last 7 days. Returns nulls when Query Store is not READ_WRITE (actual_state 2).
SET NOCOUNT ON;
DECLARE @on bit = (SELECT CASE WHEN actual_state = 2 THEN 1 ELSE 0 END FROM sys.database_query_store_options);
DECLARE @since datetimeoffset = DATEADD(DAY, -7, SYSDATETIMEOFFSET());
DECLARE @notext bit = 0; -- wrapper substitutes 1 when COLLECTOR_NO_SQL_TEXT=1
;WITH agg AS (
  SELECT q.query_id, q.query_hash, q.query_text_id,
         executions = SUM(rs.count_executions),
         total_duration_ms = SUM(rs.avg_duration * rs.count_executions) / 1000.0,
         total_cpu_ms = SUM(rs.avg_cpu_time * rs.count_executions) / 1000.0,
         total_logical_reads = SUM(rs.avg_logical_io_reads * rs.count_executions),
         max_duration_ms = MAX(rs.max_duration) / 1000.0,
         avg_rows = AVG(rs.avg_rowcount)
  FROM sys.query_store_query q
  JOIN sys.query_store_plan p ON p.query_id = q.query_id
  JOIN sys.query_store_runtime_stats rs ON rs.plan_id = p.plan_id
  JOIN sys.query_store_runtime_stats_interval i ON i.runtime_stats_interval_id = rs.runtime_stats_interval_id
  WHERE i.start_time >= @since
  GROUP BY q.query_id, q.query_hash, q.query_text_id
), txt AS (
  SELECT a.*, avg_duration_ms = a.total_duration_ms / NULLIF(a.executions,0),
         sql_text = CASE WHEN @notext = 1 THEN NULL ELSE LEFT(qt.query_sql_text, 1000) END
  FROM agg a JOIN sys.query_store_query_text qt ON qt.query_text_id = a.query_text_id
)
SELECT
  enabled = @on, window_days = 7,
  (SELECT desired_state_desc, actual_state_desc, readonly_reason, max_storage_size_mb, current_storage_size_mb, stale_query_threshold_days
   FROM sys.database_query_store_options FOR JSON PATH, WITHOUT_ARRAY_WRAPPER) AS options,
  (SELECT COUNT(*) FROM txt) AS distinct_queries,
  (SELECT (SELECT TOP 25 query_id, executions, total_duration_ms, avg_duration_ms, total_cpu_ms, total_logical_reads, avg_rows, sql_text
           FROM txt WHERE @on = 1 ORDER BY total_duration_ms DESC FOR JSON PATH)) AS top_by_total_duration,
  (SELECT (SELECT TOP 25 query_id, executions, total_duration_ms, avg_duration_ms, sql_text
           FROM txt WHERE @on = 1 ORDER BY executions DESC FOR JSON PATH)) AS top_by_executions,
  (SELECT (SELECT TOP 25 query_id, executions, total_cpu_ms, avg_duration_ms, sql_text
           FROM txt WHERE @on = 1 ORDER BY total_cpu_ms DESC FOR JSON PATH)) AS top_by_cpu,
  (SELECT (SELECT TOP 25 query_id, executions, total_logical_reads, avg_duration_ms, sql_text
           FROM txt WHERE @on = 1 ORDER BY total_logical_reads DESC FOR JSON PATH)) AS top_by_logical_reads,
  (SELECT (SELECT TOP 25 query_id, executions, avg_duration_ms, max_duration_ms, sql_text
           FROM txt WHERE @on = 1 AND avg_duration_ms > 5000 ORDER BY avg_duration_ms DESC FOR JSON PATH)) AS long_running_avg_over_5s,
  (SELECT COUNT(*) FROM txt WHERE avg_duration_ms > 5000) AS long_running_count
FOR JSON PATH, WITHOUT_ARRAY_WRAPPER;

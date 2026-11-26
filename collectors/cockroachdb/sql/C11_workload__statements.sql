WITH s AS (
  SELECT encode(fingerprint_id, 'hex') AS fingerprint, app_name, metadata->>'query' AS query, metadata->>'stmtType' AS stmt_type,
         (metadata->>'fullScan')::BOOL AS full_scan, (metadata->>'implicitTxn')::BOOL AS implicit_txn,
         (statistics->'statistics'->>'cnt')::INT8 AS cnt,
         (statistics->'statistics'->'svcLat'->>'mean')::FLOAT8 AS svc_mean_s,
         (statistics->'statistics'->'runLat'->>'mean')::FLOAT8 AS run_mean_s,
         (statistics->'statistics'->>'maxRetries')::INT8 AS max_retries,
         (statistics->'statistics'->>'failureCount')::INT8 AS failures,
         (statistics->'statistics'->'rowsRead'->>'mean')::FLOAT8 AS rows_read_mean,
         (statistics->'statistics'->'rowsWritten'->>'mean')::FLOAT8 AS rows_written_mean,
         (statistics->'execution_statistics'->'contentionTime'->>'mean')::FLOAT8 AS contention_mean_s,
         (statistics->'execution_statistics'->>'cnt')::INT8 AS sampled_cnt,
         index_recommendations, aggregated_ts
  FROM crdb_internal.statement_statistics
  WHERE metadata->>'db' = current_database() AND aggregated_ts > now() - INTERVAL '24 hours'
    AND app_name NOT LIKE '$ internal%' AND app_name NOT LIKE '%crdb_collector%'
),
n AS (
  SELECT fingerprint, min(query) AS query, min(stmt_type) AS stmt_type, bool_or(full_scan) AS full_scan, bool_or(implicit_txn) AS implicit_txn,
         sum(cnt) AS calls, sum(cnt::FLOAT8 * svc_mean_s) * 1000 AS total_ms, (sum(cnt::FLOAT8 * svc_mean_s) / GREATEST(sum(cnt),1)::FLOAT8) * 1000 AS mean_ms,
         max(max_retries) AS max_retries, sum(failures) AS failures, max(rows_read_mean) AS rows_read_mean, max(rows_written_mean) AS rows_written_mean,
         (sum(coalesce(sampled_cnt,0)::FLOAT8 * coalesce(contention_mean_s,0)) / GREATEST(sum(coalesce(sampled_cnt,0)),1)::FLOAT8) * 1000 AS contention_mean_ms,
         string_agg(DISTINCT app_name, ',') AS apps, min(aggregated_ts) AS first_ts, max(aggregated_ts) AS last_ts,
         bool_or(array_length(index_recommendations, 1) > 0) AS has_index_recommendation
  FROM s GROUP BY 1
),
scrub AS (
  SELECT fingerprint, calls, round(total_ms::NUMERIC, 1) AS total_ms, round(mean_ms::NUMERIC, 3) AS mean_ms, max_retries, failures, round(contention_mean_ms::NUMERIC, 3) AS contention_mean_ms,
         rows_read_mean, rows_written_mean, full_scan, implicit_txn, stmt_type, apps, has_index_recommendation,
         CASE WHEN :NOSQL THEN NULL ELSE left(query, 2000) END AS query
  FROM n
)
SELECT json_build_object(
  'available', true,
  'window', '24h of aggregated statement statistics (in-memory + persisted), current database, excluding internal apps',
  'statement_count', (SELECT count(*) FROM scrub),
  'total_calls', (SELECT coalesce(sum(calls),0) FROM scrub),
  'total_time_ms', (SELECT coalesce(round(sum(total_ms),0),0) FROM scrub),
  'by_kind', (SELECT coalesce(json_agg(x ORDER BY calls DESC), '[]') FROM (SELECT stmt_type, count(*) AS statements, sum(calls) AS calls, round(sum(total_ms),0) AS total_ms FROM scrub GROUP BY 1) x),
  'top_by_total_time', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT fingerprint, calls, total_ms, mean_ms, max_retries, contention_mean_ms, full_scan, query FROM scrub ORDER BY total_ms DESC LIMIT 25) x),
  'top_by_calls', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT fingerprint, calls, total_ms, mean_ms, implicit_txn, query FROM scrub ORDER BY calls DESC LIMIT 25) x),
  'top_by_mean_time', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT fingerprint, calls, mean_ms, rows_read_mean, full_scan, query FROM scrub WHERE calls >= 10 ORDER BY mean_ms DESC LIMIT 25) x),
  'top_by_contention', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT fingerprint, calls, contention_mean_ms, max_retries, query FROM scrub WHERE contention_mean_ms > 0 ORDER BY contention_mean_ms DESC LIMIT 25) x),
  'top_by_retries', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT fingerprint, calls, max_retries, failures, query FROM scrub WHERE max_retries > 0 ORDER BY max_retries DESC LIMIT 25) x),
  'full_scan_statements', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT fingerprint, calls, rows_read_mean, query FROM scrub WHERE full_scan ORDER BY calls DESC LIMIT 25) x),
  'statements_with_index_recommendations', (SELECT count(*) FROM scrub WHERE has_index_recommendation),
  'explicit_transaction_statements', (SELECT count(*) FROM scrub WHERE NOT implicit_txn),
  'applications', (SELECT coalesce(json_agg(x ORDER BY calls DESC), '[]') FROM (SELECT app_name, sum(cnt) AS calls, count(DISTINCT fingerprint) AS statements FROM s GROUP BY 1 ORDER BY 2 DESC LIMIT 25) x),
  'feature_usage', json_build_object(
      'select_for_update_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE query ~* '\bFOR (UPDATE|SHARE)\b'),
      'upsert_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE stmt_type = 'TypeDML' AND query ~* '^\s*UPSERT|ON CONFLICT'),
      'as_of_system_time_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE query ~* 'AS OF SYSTEM TIME'),
      'ddl_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE stmt_type = 'TypeDDL'),
      'sequence_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE query ~* '\b(nextval|currval|setval)\b'),
      'savepoint_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE query ~* '^\s*(SAVEPOINT|RELEASE|ROLLBACK TO)'),
      'changefeed_or_export_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE query ~* '^\s*(CREATE CHANGEFEED|EXPORT|IMPORT|BACKUP|RESTORE)'))
) FROM n LIMIT 1;

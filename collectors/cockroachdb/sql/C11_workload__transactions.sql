WITH t AS (
  SELECT encode(fingerprint_id, 'hex') AS fingerprint, app_name,
         (statistics->'statistics'->>'cnt')::INT8 AS cnt, (statistics->'statistics'->'svcLat'->>'mean')::FLOAT8 AS svc_mean_s,
         (statistics->'statistics'->>'maxRetries')::INT8 AS max_retries, (statistics->'statistics'->'numRows'->>'mean')::FLOAT8 AS rows_mean,
         array_length(ARRAY(SELECT jsonb_array_elements_text(metadata->'stmtFingerprintIDs')), 1) AS statements_per_txn,
         (statistics->'execution_statistics'->'contentionTime'->>'mean')::FLOAT8 AS contention_mean_s, (statistics->'execution_statistics'->>'cnt')::INT8 AS sampled_cnt
  FROM crdb_internal.transaction_statistics
  WHERE aggregated_ts > now() - INTERVAL '24 hours' AND app_name NOT LIKE '$ internal%'
),
n AS (
  SELECT fingerprint, string_agg(DISTINCT app_name, ',') AS apps, sum(cnt) AS calls, (sum(cnt::FLOAT8 * svc_mean_s) / GREATEST(sum(cnt),1)::FLOAT8) * 1000 AS mean_ms,
         max(max_retries) AS max_retries, max(statements_per_txn) AS statements_per_txn,
         (sum(coalesce(sampled_cnt,0)::FLOAT8 * coalesce(contention_mean_s,0)) / GREATEST(sum(coalesce(sampled_cnt,0)),1)::FLOAT8) * 1000 AS contention_mean_ms
  FROM t GROUP BY 1
)
SELECT json_build_object(
  'available', true,
  'window', '24h, cluster-wide (transaction statistics are not scoped by database)',
  'transaction_fingerprints', (SELECT count(*) FROM n),
  'total_transactions', (SELECT coalesce(sum(calls),0) FROM n),
  'transactions_per_hour', (SELECT coalesce(round(sum(calls) / 24.0, 0),0) FROM n),
  'multi_statement_transactions', (SELECT count(*) FROM n WHERE statements_per_txn > 1),
  'max_statements_in_a_transaction', (SELECT max(statements_per_txn) FROM n),
  'fingerprints_with_retries', (SELECT count(*) FROM n WHERE max_retries > 0),
  'top_by_calls', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT fingerprint, apps, calls, round(mean_ms::NUMERIC,3) AS mean_ms, statements_per_txn, max_retries FROM n ORDER BY calls DESC LIMIT 25) x),
  'top_by_retries', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT fingerprint, apps, calls, max_retries, round(contention_mean_ms::NUMERIC,3) AS contention_mean_ms FROM n WHERE max_retries > 0 ORDER BY max_retries DESC, calls DESC LIMIT 25) x),
  'top_by_mean_time', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT fingerprint, apps, calls, round(mean_ms::NUMERIC,1) AS mean_ms, statements_per_txn FROM n WHERE calls >= 10 ORDER BY mean_ms DESC LIMIT 25) x),
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'medium' AS severity, 'TRANSACTION_RETRIES_OBSERVED' AS code,
             'Transaction fingerprints with serialization retries in the last 24h; contention exists today and will follow the data. Consider READ COMMITTED, key design or SELECT FOR UPDATE on the new cluster' AS message,
             count(*) AS count, NULL::json AS objects FROM n WHERE max_retries > 0 HAVING count(*) > 0
  ) f)
) FROM n LIMIT 1;

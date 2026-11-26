WITH a AS (SELECT * FROM pg_stat_activity WHERE backend_type = 'client backend' AND pid <> pg_backend_pid()),
px AS (SELECT count(*) AS n, round(EXTRACT(EPOCH FROM max(now() - prepared))::numeric, 1) AS oldest_seconds FROM pg_prepared_xacts),
locks AS (
  SELECT count(*) FILTER (WHERE NOT granted) AS waiting, count(*) FILTER (WHERE locktype = 'advisory') AS advisory_held,
         count(*) FILTER (WHERE mode IN ('AccessExclusiveLock','ExclusiveLock','ShareRowExclusiveLock') AND granted) AS exclusive_held
  FROM pg_locks
),
recent_ddl AS (
  SELECT count(*) FILTER (WHERE age(now(), xmin_ts) < interval '7 days') AS relations_changed_7d FROM (
     SELECT NULL::timestamptz AS xmin_ts LIMIT 0) x
)
SELECT json_build_object(
  'longest_open_transaction_seconds', (SELECT round(EXTRACT(EPOCH FROM max(now() - xact_start))::numeric, 1) FROM a WHERE xact_start IS NOT NULL),
  'transactions_open_over_5_min', (SELECT count(*) FROM a WHERE xact_start IS NOT NULL AND now() - xact_start > interval '5 minutes'),
  'idle_in_transaction_sessions', (SELECT count(*) FROM a WHERE state LIKE 'idle in transaction%'),
  'idle_in_transaction_max_seconds', (SELECT round(EXTRACT(EPOCH FROM max(now() - state_change))::numeric, 1) FROM a WHERE state LIKE 'idle in transaction%'),
  'prepared_transactions', (SELECT n FROM px),
  'oldest_prepared_transaction_seconds', (SELECT oldest_seconds FROM px),
  'max_prepared_transactions', current_setting('max_prepared_transactions')::int,
  'lock_waiters_now', (SELECT waiting FROM locks),
  'advisory_locks_held_now', (SELECT advisory_held FROM locks),
  'exclusive_locks_held_now', (SELECT exclusive_held FROM locks),
  'deadlocks_since_reset', (SELECT deadlocks FROM pg_stat_database WHERE datname = current_database()),
  'settings', json_build_object(
      'statement_timeout', current_setting('statement_timeout'),
      'lock_timeout', current_setting('lock_timeout'),
      'idle_in_transaction_session_timeout', current_setting('idle_in_transaction_session_timeout'),
      'idle_session_timeout', (SELECT setting FROM pg_settings WHERE name = 'idle_session_timeout'),
      'default_transaction_isolation', current_setting('default_transaction_isolation'),
      'default_transaction_read_only', current_setting('default_transaction_read_only'),
      'default_transaction_deferrable', current_setting('default_transaction_deferrable'),
      'log_statement', current_setting('log_statement'),
      'log_min_duration_statement', current_setting('log_min_duration_statement'),
      'deadlock_timeout', current_setting('deadlock_timeout')),
  'ddl_frequency_note', 'PostgreSQL does not record DDL history; see C11_workload.statements.feature_usage.ddl_calls (pg_stat_statements) and ask the customer about deploy cadence. Replicator must be paused for DDL.',
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'medium' AS severity, 'LONG_OPEN_TRANSACTIONS' AS code,
             'Transactions open longer than 5 minutes at collection time; long transactions delay Replicator snapshot consistency and hold locks' AS message,
             count(*) AS count, NULL::json AS objects FROM a WHERE xact_start IS NOT NULL AND now() - xact_start > interval '5 minutes' HAVING count(*) > 0
      UNION ALL
      SELECT 'high', 'PREPARED_TRANSACTIONS_IN_USE',
             'Two-phase commit (PREPARE TRANSACTION / XA) in use; CockroachDB does not support XA. Application transaction managers must change',
             n, NULL FROM px WHERE n > 0
      UNION ALL
      SELECT 'medium', 'XA_ENABLED',
             'max_prepared_transactions > 0; confirm whether XA/2PC is used by the application',
             1, NULL WHERE current_setting('max_prepared_transactions')::int > 0
      UNION ALL
      SELECT 'info', 'DEFAULT_ISOLATION',
             'Source default isolation is ' || current_setting('default_transaction_isolation') || '; CockroachDB defaults to SERIALIZABLE and supports READ COMMITTED (v23.2+). Decide per workload and plan retry handling',
             1, NULL
  ) f)
);

SELECT json_build_object(
  'open_transactions', (SELECT count(*) FROM crdb_internal.cluster_transactions WHERE application_name NOT LIKE '$ internal%'),
  'longest_open_transaction_seconds', (SELECT round(EXTRACT(EPOCH FROM max(now() - start))::NUMERIC, 1) FROM crdb_internal.cluster_transactions WHERE application_name NOT LIKE '$ internal%'),
  'transactions_open_over_5_min', (SELECT count(*) FROM crdb_internal.cluster_transactions WHERE application_name NOT LIKE '$ internal%' AND now() - start > INTERVAL '5 minutes'),
  'transactions_with_retries_now', (SELECT count(*) FROM crdb_internal.cluster_transactions WHERE num_retries > 0),
  'schema_changes_in_progress', (SELECT count(*) FROM crdb_internal.jobs WHERE job_type IN ('SCHEMA CHANGE','NEW SCHEMA CHANGE') AND status IN ('running','pending','paused')),
  'schema_changes_last_7d', (SELECT count(*) FROM crdb_internal.jobs WHERE job_type IN ('SCHEMA CHANGE','NEW SCHEMA CHANGE') AND created > now() - INTERVAL '7 days'),
  'schema_changes_last_30d', (SELECT count(*) FROM crdb_internal.jobs WHERE job_type IN ('SCHEMA CHANGE','NEW SCHEMA CHANGE') AND created > now() - INTERVAL '30 days'),
  'lock_waiters_now', (SELECT count(*) FROM crdb_internal.cluster_locks WHERE NOT granted),
  'session_defaults', json_build_object(
      'default_transaction_isolation', (SELECT value FROM crdb_internal.cluster_settings WHERE variable = 'sql.defaults.default_transaction_isolation'),
      'read_committed_enabled', (SELECT value FROM crdb_internal.cluster_settings WHERE variable = 'sql.txn.read_committed_isolation.enabled'),
      'statement_timeout', (SELECT value FROM crdb_internal.cluster_settings WHERE variable = 'sql.defaults.statement_timeout'),
      'idle_in_transaction_session_timeout', (SELECT value FROM crdb_internal.cluster_settings WHERE variable = 'sql.defaults.idle_in_transaction_session_timeout'),
      'gc_ttl_default', (SELECT value FROM crdb_internal.cluster_settings WHERE variable = 'kv.gc.ttl')),
  'database_gc_ttlseconds', (SELECT substring(raw_config_sql FROM 'gc.ttlseconds = (\d+)')::INT8 FROM crdb_internal.zones WHERE database_name = current_database() AND table_name IS NULL AND raw_config_sql IS NOT NULL LIMIT 1),
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'medium' AS severity, 'FREQUENT_SCHEMA_CHANGES' AS code,
             'More than 20 schema change jobs in the last 30 days; LDR, PCR and changefeeds all need a DDL freeze during the migration window' AS message,
             count(*) AS count, NULL::json AS objects FROM crdb_internal.jobs WHERE job_type IN ('SCHEMA CHANGE','NEW SCHEMA CHANGE') AND created > now() - INTERVAL '30 days' HAVING count(*) > 20
      UNION ALL
      SELECT 'medium', 'LONG_OPEN_TRANSACTIONS',
             'Transactions open longer than 5 minutes at collection time; they hold intents and delay consistent snapshots',
             count(*), NULL FROM crdb_internal.cluster_transactions WHERE application_name NOT LIKE '$ internal%' AND now() - start > INTERVAL '5 minutes' HAVING count(*) > 0
  ) f)
);

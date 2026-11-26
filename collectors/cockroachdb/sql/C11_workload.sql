SELECT json_build_object(
  'note', 'Statement and transaction statistics are aggregated by CockroachDB (sql.stats.flush.interval); the 24h window covers what is retained in memory plus persisted rows',
  'stats_settings', (SELECT json_object_agg(variable, value) FROM crdb_internal.cluster_settings WHERE variable IN ('sql.stats.flush.interval','sql.stats.persisted_rows.max','sql.metrics.statement_details.enabled','sql.metrics.transaction_details.enabled','sql.contention.event_store.capacity','sql.txn_stats.sample_rate','sql.stats.automatic_collection.enabled'))
);
